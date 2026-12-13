package jvm;

import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.ClassWriter;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.ClassNode;
import org.objectweb.asm.tree.FieldInsnNode;
import org.objectweb.asm.tree.InsnList;
import org.objectweb.asm.tree.InsnNode;
import org.objectweb.asm.tree.IntInsnNode;
import org.objectweb.asm.tree.LdcInsnNode;
import org.objectweb.asm.tree.MethodInsnNode;
import org.objectweb.asm.tree.MethodNode;
import org.objectweb.asm.tree.VarInsnNode;

import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.lang.reflect.Array;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.net.URL;
import java.net.URLClassLoader;
import java.util.ArrayList;
import java.util.Enumeration;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.jar.JarEntry;
import java.util.jar.JarFile;

/**
 * 修复 dex2jar 转换后的字符串表。
 *
 * <p>部分载荷类的 {@code <clinit>} 被 d2j 转成了
 * {@code System.arraycopy(empty, 0, decoded, 0, len)}，把解码结果写进了临时数组，
 * 真正的 {@code static final short[]/byte[]/int[]/long[]} 仍是全 0。
 * Android 跑 DEX 没这个问题，JVM 上所有字符串（含请求头、base URL）都会变成同一个乱码字符。
 *
 * <p>这里有两层修复：
 * <ul>
 *   <li><b>加载前</b>：用 ASM 改写 {@code <clinit>} 里反置的 arraycopy。必须在类初始化前做，
 *       否则像 AiDj 这种在 {@code <clinit>} 里直接解 hex 的类会先抛
 *       {@code ExceptionInInitializerError}，类进入 erroneous 状态后再也救不回来。</li>
 *   <li><b>加载后</b>：对已经初始化成功、但字符串表仍全 0 的类，反射调用载荷自带的
 *       {@code $d2j$hex$...$decode_X}，用 Unsafe 写回 final 字段。</li>
 * </ul>
 */
final class PayloadFix {

    private static final String[] TABLE_DESCS = {"[S", "[B", "[I", "[J"};

    static {
        Pkcs7Compat.install();
    }

    private PayloadFix() {
    }

    /** 创建一个会在 defineClass 前修补 {@code <clinit>} 的载荷 loader。 */
    static URLClassLoader newLoader(File payload, ClassLoader parent) throws IOException {
        final URL url = payload.toURI().toURL();
        return new URLClassLoader(new URL[]{url}, parent) {
            @Override
            protected Class<?> findClass(String name) throws ClassNotFoundException {
                String path = name.replace('.', '/') + ".class";
                try (InputStream in = getResourceAsStream(path)) {
                    if (in != null) {
                        byte[] raw = in.readAllBytes();
                        byte[] fixed = patchClass(raw);
                        if (fixed != null) {
                            System.out.println("[fix] pre-patched " + name);
                            return defineClass(name, fixed, 0, fixed.length);
                        }
                    }
                } catch (Throwable t) {
                    // 修补失败就按原字节加载，至少不阻断其它类
                }
                return super.findClass(name);
            }
        };
    }

    /** 扫描 jar 中所有带字符串表的类并尝试修复。 */
    static void repairAll(URLClassLoader loader, File payload) {
        if (payload == null || !payload.isFile()) return;
        // 先按依赖顺序修共享表：SC 是字符串解码器，wD/Pan 在静态初始化时就会读它。
        // 若让扫描顺序决定，wD 可能先用全 0 表初始化，搜索路径仍会坏。
        repairByName(loader, "com.github.catvod.spider.merge.SC");
        repairByName(loader, "com.github.catvod.spider.merge.wD");
        repairByName(loader, "com.github.catvod.spider.Pan");
        int fixed = 0;
        try (JarFile jf = new JarFile(payload)) {
            Enumeration<JarEntry> en = jf.entries();
            while (en.hasMoreElements()) {
                JarEntry e = en.nextElement();
                String name = e.getName();
                if (!name.endsWith(".class")) continue;
                try (InputStream in = jf.getInputStream(e)) {
                    byte[] bytes = in.readAllBytes();
                    if (!hasTable(bytes)) continue;
                    String className = name.substring(0, name.length() - 6).replace('/', '.');
                    if (repair(loader, className, bytes)) fixed++;
                } catch (Throwable ignored) {
                }
            }
        } catch (Throwable t) {
            System.out.println("[fix] payload scan failed: " + t);
        }
        if (fixed > 0) System.out.println("[fix] repaired " + fixed + " string table(s)");
    }

    private static void repairByName(URLClassLoader loader, String className) {
        try (InputStream in = loader.getResourceAsStream(className.replace('.', '/') + ".class")) {
            if (in == null) return;
            byte[] bytes = in.readAllBytes();
            if (hasTable(bytes)) repair(loader, className, bytes);
        } catch (Throwable ignored) {
        }
    }

    private static boolean hasTable(byte[] bytes) {
        final boolean[] field = {false};
        final boolean[] decode = {false};
        try {
            new ClassReader(bytes).accept(new ClassVisitor(Opcodes.ASM9) {
                @Override
                public org.objectweb.asm.FieldVisitor visitField(int access, String name, String desc, String sig, Object value) {
                    if ((access & Opcodes.ACC_STATIC) != 0 && isTable(desc)) field[0] = true;
                    return null;
                }

                @Override
                public MethodVisitor visitMethod(int access, String name, String desc, String sig, String[] ex) {
                    if (name.contains("decode_") && desc.startsWith("(Ljava/lang/String;)")) decode[0] = true;
                    return null;
                }
            }, ClassReader.SKIP_CODE | ClassReader.SKIP_DEBUG | ClassReader.SKIP_FRAMES);
        } catch (Throwable ignored) {
            return false;
        }
        return field[0] && decode[0];
    }

    private static boolean isTable(String desc) {
        for (String d : TABLE_DESCS) if (d.equals(desc)) return true;
        return false;
    }

    // ---------------------------------------------------------------- 加载前字节码修补

    /**
     * 修补单个 class。只改 {@code <clinit>} 里这种固定形态：
     *
     * <pre>
     *   newarray T
     *   astore n
     *   aload n
     *   iconst_0
     *   ldc "hex"
     *   invokestatic decode_X(String) -> T[]
     *   iconst_0
     *   sipush len
     *   invokestatic System.arraycopy(Object,int,Object,int,int)
     *   aload n
     *   putstatic table : T[]
     * </pre>
     *
     * 改成：
     *
     * <pre>
     *   ldc "hex"
     *   invokestatic decode_X(String) -> T[]
     *   astore n
     *   aload n
     *   putstatic table : T[]
     * </pre>
     *
     * 返回 null 表示没有需要修补的字节码。
     */
    static byte[] patchClass(byte[] raw) {
        try {
            ClassNode cn = new ClassNode();
            new ClassReader(raw).accept(cn, ClassReader.EXPAND_FRAMES);
            boolean changed = false;
            for (MethodNode m : cn.methods) {
                if ("<clinit>".equals(m.name) && patchClinit(m)) changed = true;
            }
            if (!changed) return null;
            ClassWriter cw = new ClassWriter(ClassWriter.COMPUTE_FRAMES | ClassWriter.COMPUTE_MAXS) {
                @Override
                protected String getCommonSuperClass(String a, String b) {
                    return "java/lang/Object";
                }
            };
            cn.accept(cw);
            return cw.toByteArray();
        } catch (Throwable t) {
            System.out.println("[fix] patchClass failed: " + t);
            return null;
        }
    }

    private static boolean patchClinit(MethodNode m) {
        boolean changed = false;
        AbstractInsnNode insn = m.instructions.getFirst();
        while (insn != null) {
            AbstractInsnNode next = insn.getNext();
            if (insn instanceof MethodInsnNode) {
                MethodInsnNode call = (MethodInsnNode) insn;
                if (isArraycopy(call)) {
                    Patch p = match(call);
                    if (p != null) {
                        replace(m, p);
                        changed = true;
                    }
                }
            }
            insn = next;
        }
        return changed;
    }

    private static boolean isArraycopy(MethodInsnNode call) {
        return "java/lang/System".equals(call.owner)
                && "arraycopy".equals(call.name)
                && "(Ljava/lang/Object;ILjava/lang/Object;II)V".equals(call.desc);
    }

    private static Patch match(MethodInsnNode call) {
        // 从后往前匹配：len, destPos, decode, hex, srcPos, aload, astore, newarray
        AbstractInsnNode len = call.getPrevious();
        if (!isIntConst(len)) return null;
        AbstractInsnNode destPos = len.getPrevious();
        if (!isIconst0(destPos)) return null;
        AbstractInsnNode decodeNode = destPos.getPrevious();
        if (!(decodeNode instanceof MethodInsnNode)) return null;
        MethodInsnNode decode = (MethodInsnNode) decodeNode;
        if (!decode.name.contains("decode_")
                || !decode.desc.startsWith("(Ljava/lang/String;)")) return null;
        Type ret = Type.getReturnType(decode.desc);
        if (ret.getSort() != Type.ARRAY) return null;
        AbstractInsnNode hexNode = decode.getPrevious();
        if (!(hexNode instanceof LdcInsnNode)) return null;
        Object cst = ((LdcInsnNode) hexNode).cst;
        if (!(cst instanceof String)) return null;
        String hex = (String) cst;
        AbstractInsnNode srcPos = hexNode.getPrevious();
        if (!isIconst0(srcPos)) return null;
        AbstractInsnNode srcLoad = srcPos.getPrevious();
        if (!(srcLoad instanceof VarInsnNode) || srcLoad.getOpcode() != Opcodes.ALOAD) return null;
        int var = ((VarInsnNode) srcLoad).var;
        AbstractInsnNode store = srcLoad.getPrevious();
        if (!(store instanceof VarInsnNode) || store.getOpcode() != Opcodes.ASTORE
                || ((VarInsnNode) store).var != var) return null;
        AbstractInsnNode newArray = store.getPrevious();
        if (!(newArray instanceof IntInsnNode) || newArray.getOpcode() != Opcodes.NEWARRAY) return null;
        int operand = ((IntInsnNode) newArray).operand;
        if (!sameArray(operand, ret)) return null;

        AbstractInsnNode after = call.getNext();
        if (!(after instanceof VarInsnNode) || after.getOpcode() != Opcodes.ALOAD
                || ((VarInsnNode) after).var != var) return null;
        AbstractInsnNode put = after.getNext();
        if (!(put instanceof FieldInsnNode) || put.getOpcode() != Opcodes.PUTSTATIC) return null;
        FieldInsnNode field = (FieldInsnNode) put;
        if (!field.desc.equals(ret.getDescriptor())) return null;

        Patch p = new Patch();
        p.start = newArray;
        p.end = field;
        p.var = var;
        p.hex = hex;
        p.decode = decode;
        p.field = field;
        return p;
    }

    private static boolean sameArray(int operand, Type ret) {
        String desc = ret.getDescriptor();
        switch (operand) {
            case Opcodes.T_BYTE:
                return "[B".equals(desc);
            case Opcodes.T_SHORT:
                return "[S".equals(desc);
            case Opcodes.T_INT:
                return "[I".equals(desc);
            case Opcodes.T_LONG:
                return "[J".equals(desc);
            default:
                return false;
        }
    }

    private static boolean isIntConst(AbstractInsnNode n) {
        if (n == null) return false;
        if (n instanceof IntInsnNode) return true;
        if (n instanceof LdcInsnNode) return ((LdcInsnNode) n).cst instanceof Integer;
        return false;
    }

    private static boolean isIconst0(AbstractInsnNode n) {
        return n instanceof InsnNode && n.getOpcode() == Opcodes.ICONST_0;
    }

    private static void replace(MethodNode m, Patch p) {
        InsnList list = new InsnList();
        list.add(new LdcInsnNode(p.hex));
        list.add(new MethodInsnNode(Opcodes.INVOKESTATIC, p.decode.owner, p.decode.name, p.decode.desc, p.decode.itf));
        list.add(new VarInsnNode(Opcodes.ASTORE, p.var));
        list.add(new VarInsnNode(Opcodes.ALOAD, p.var));
        list.add(new FieldInsnNode(Opcodes.PUTSTATIC, p.field.owner, p.field.name, p.field.desc));
        m.instructions.insertBefore(p.start, list);
        AbstractInsnNode n = p.start;
        while (n != null) {
            AbstractInsnNode next = n.getNext();
            boolean stop = n == p.end;
            m.instructions.remove(n);
            if (stop) break;
            n = next;
        }
    }

    private static final class Patch {
        AbstractInsnNode start;
        AbstractInsnNode end;
        int var;
        String hex;
        MethodInsnNode decode;
        FieldInsnNode field;
    }

    // ---------------------------------------------------------------- 加载后反射兜底

    private static boolean repair(URLClassLoader loader, String className, byte[] bytes) {
        try {
            Class<?> c = Class.forName(className, true, loader);
            List<Field> targets = new ArrayList<>();
            Map<Class<?>, Method> decoders = new HashMap<>();
            for (Field f : c.getDeclaredFields()) {
                if (Modifier.isStatic(f.getModifiers()) && f.getType().isArray()
                        && isTable("[" + arrayDesc(f.getType()))) targets.add(f);
            }
            if (targets.isEmpty()) return false;
            for (Method m : c.getDeclaredMethods()) {
                if (!Modifier.isStatic(m.getModifiers())) continue;
                if (m.getParameterCount() != 1 || m.getParameterTypes()[0] != String.class) continue;
                if (!m.getName().contains("decode_")) continue;
                Class<?> rt = m.getReturnType();
                if (rt.isArray() && isTable("[" + arrayDesc(rt))) decoders.put(rt, m);
            }
            if (decoders.isEmpty()) return false;
            List<String> hexes = findHexStrings(bytes);
            if (hexes.isEmpty()) return false;
            boolean changed = false;
            for (Field f : targets) {
                f.setAccessible(true);
                Object cur = f.get(null);
                if (cur == null || !allZero(cur)) continue;
                Method decode = decoders.get(f.getType());
                if (decode == null) continue;
                decode.setAccessible(true);
                for (String hex : hexes) {
                    try {
                        Object fixed = decode.invoke(null, hex);
                        if (fixed != null && Array.getLength(fixed) == Array.getLength(cur)) {
                            setStaticField(f, fixed);
                            System.out.println("[fix] " + className + "#" + f.getName()
                                    + " " + f.getType().getSimpleName() + " repaired len=" + Array.getLength(fixed));
                            changed = true;
                            break;
                        }
                    } catch (Throwable ignored) {
                    }
                }
            }
            return changed;
        } catch (Throwable t) {
            return false;
        }
    }

    private static String arrayDesc(Class<?> type) {
        if (type == short[].class) return "S";
        if (type == byte[].class) return "B";
        if (type == int[].class) return "I";
        if (type == long[].class) return "J";
        return "";
    }

    /** 收集 <clinit> 中传给 decode_X 的十六进制常量。 */
    private static List<String> findHexStrings(byte[] bytes) {
        final List<String> out = new ArrayList<>();
        try {
            new ClassReader(bytes).accept(new ClassVisitor(Opcodes.ASM9) {
                @Override
                public MethodVisitor visitMethod(int access, String name, String desc, String sig, String[] ex) {
                    if (!"<clinit>".equals(name)) return null;
                    return new MethodVisitor(Opcodes.ASM9) {
                        private String last;

                        @Override
                        public void visitLdcInsn(Object value) {
                            if (value instanceof String) last = (String) value;
                        }

                        @Override
                        public void visitMethodInsn(int op, String owner, String name, String desc, boolean itf) {
                            if (name != null && name.contains("decode_") && last != null) out.add(last);
                        }
                    };
                }
            }, ClassReader.SKIP_FRAMES);
        } catch (Throwable ignored) {
        }
        return out;
    }

    private static boolean allZero(Object a) {
        int n = Array.getLength(a);
        for (int i = 0; i < n; i++) {
            Object v = Array.get(a, i);
            if (v instanceof Number && ((Number) v).longValue() != 0L) return false;
        }
        return true;
    }

    private static void setStaticField(Field f, Object value) throws Exception {
        try {
            Field uf = sun.misc.Unsafe.class.getDeclaredField("theUnsafe");
            uf.setAccessible(true);
            sun.misc.Unsafe unsafe = (sun.misc.Unsafe) uf.get(null);
            Object base = unsafe.staticFieldBase(f);
            long off = unsafe.staticFieldOffset(f);
            unsafe.putObject(base, off, value);
        } catch (Throwable t) {
            f.set(null, value);
        }
    }
}

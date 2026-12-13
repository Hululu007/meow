package jvm;

import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;

import java.io.File;
import java.io.InputStream;
import java.lang.reflect.Array;
import java.lang.reflect.Field;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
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
 * <p>这里在类初始化后重新调用载荷自带的 {@code $d2j$hex$...$decode_X}，
 * 用 Unsafe 写回 final 字段。只处理确实全 0 的表，正常类不动。
 */
final class PayloadFix {

    private static final String[] TABLE_DESCS = {"[S", "[B", "[I", "[J"};

    private PayloadFix() {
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

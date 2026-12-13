package jvm;

import com.github.unidbg.AndroidEmulator;
import com.github.unidbg.EmulatorBuilder;
import com.github.unidbg.linux.android.AndroidEmulatorBuilder;
import com.github.unidbg.linux.android.AndroidResolver;
import com.github.unidbg.linux.android.dvm.AbstractJni;
import com.github.unidbg.linux.android.dvm.DalvikModule;
import com.github.unidbg.linux.android.dvm.DvmClass;
import com.github.unidbg.linux.android.dvm.DvmObject;
import com.github.unidbg.linux.android.dvm.StringObject;
import com.github.unidbg.linux.android.dvm.VM;
import com.github.unidbg.memory.Memory;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.io.PrintStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Base64;
import java.util.zip.ZipEntry;
import java.util.zip.ZipFile;

/**
 * 壳 native 解密服务（unidbg 加载 lib*guard.so，调用壳 dex 的 DexNative.decrypt）。
 *
 * <p>用法：
 * <pre>
 *   GuardCryptoMain &lt;shellJar&gt; --serve   // stdin/stdout：DECRYPT\tbase64
 *   GuardCryptoMain &lt;shellJar&gt; &lt;text&gt;    // 单次
 * </pre>
 * 只服务 HideUtils/InitOrigin.i 需要的字符串解密，不跑 getLoader。
 */
public final class GuardCryptoMain {

    public static void main(String[] args) throws Exception {
        if (args.length < 1) {
            System.err.println("usage: GuardCryptoMain <shellJar> [--serve|text]");
            System.exit(2);
        }
        File shellJar = new File(args[0]);
        if (!shellJar.isFile() || shellJar.length() == 0) {
            System.err.println("[GuardCrypto] shell jar not found: " + shellJar);
            System.exit(3);
        }
        ShellCrypto crypto = new ShellCrypto(shellJar);
        if (args.length >= 2 && "--serve".equals(args[1])) {
            serve(crypto);
        } else {
            System.out.println(crypto.decrypt(args.length >= 2 ? args[1] : ""));
        }
    }

    private static void serve(ShellCrypto crypto) throws Exception {
        PrintStream out = new PrintStream(new FileOutputStream(java.io.FileDescriptor.out), true, "UTF-8");
        BufferedReader in = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8));
        System.err.println("[GuardCrypto] ready, shell=" + crypto.shellJar.getName());
        out.println("READY");
        String line;
        while ((line = in.readLine()) != null) {
            if ("QUIT".equals(line.trim())) break;
            int tab = line.indexOf('\t');
            if (tab < 0 || !"DECRYPT".equals(line.substring(0, tab))) {
                out.println("ERR\t" + b64("bad request"));
                continue;
            }
            try {
                String plain = crypto.decrypt(unb64(line.substring(tab + 1)));
                out.println(plain == null ? "NIL" : "OK\t" + b64(plain));
            } catch (Throwable t) {
                out.println("ERR\t" + b64(String.valueOf(t)));
            }
        }
    }

    private static String b64(String s) {
        return Base64.getEncoder().encodeToString(s.getBytes(StandardCharsets.UTF_8));
    }

    private static String unb64(String s) {
        return new String(Base64.getDecoder().decode(s), StandardCharsets.UTF_8);
    }

    private static final class ShellCrypto {
        final File shellJar;
        private final AndroidEmulator emulator;
        private final VM vm;
        private final DvmClass dexNative;

        ShellCrypto(File shellJar) throws Exception {
            this.shellJar = shellJar;
            File so = extractSo(shellJar);
            if (so == null) throw new IllegalStateException("no guard so in " + shellJar.getName());
            boolean is64 = !so.getName().contains("_v7");
            AndroidEmulatorBuilder builder = is64
                    ? AndroidEmulatorBuilder.for64Bit() : AndroidEmulatorBuilder.for32Bit();
            builder.setProcessName("com.fongmi.android.tv");
            if (System.getProperty("os.name", "").toLowerCase().contains("linux")) {
                try {
                    java.lang.reflect.Field bf = EmulatorBuilder.class.getDeclaredField("backendFactories");
                    bf.setAccessible(true);
                    Object list = bf.get(builder);
                    if (list instanceof java.util.List) ((java.util.List<?>) list).clear();
                } catch (Throwable ignored) {
                }
                builder.addBackendFactory(new com.github.unidbg.arm.backend.Unicorn2Factory(true));
            }
            this.emulator = builder.build();
            Memory memory = emulator.getMemory();
            memory.setLibraryResolver(new AndroidResolver(23));
            this.vm = emulator.createDalvikVM(shellJar);
            vm.setJni(new AbstractJni() {
            });
            vm.setVerbose(Boolean.getBoolean("guardcrypto.verbose"));
            DalvikModule module = vm.loadLibrary(so, true);
            module.callJNI_OnLoad(emulator);
            this.dexNative = vm.resolveClass("com.github.catvod.spider.DexNative");
        }

        String decrypt(String s) {
            if (s == null) return null;
            DvmObject<?> result = dexNative.callStaticJniMethodObject(emulator,
                    "decrypt(Ljava/lang/String;)Ljava/lang/String;", new StringObject(vm, s));
            Object value = result == null ? null : result.getValue();
            return value == null ? null : String.valueOf(value);
        }

        private static File extractSo(File shellJar) throws Exception {
            String[] candidates = {
                    "assets/ftyguard_v8.so", "assets/ftyguard_v7.so",
                    "assets/wexguard_v8.so", "assets/wexguard_v7.so",
            };
            File dir = Files.createTempDirectory("guardcrypto-").toFile();
            try (ZipFile zip = new ZipFile(shellJar)) {
                for (String name : candidates) {
                    ZipEntry entry = zip.getEntry(name);
                    if (entry == null || entry.getSize() == 0) continue;
                    File out = new File(dir, new File(name).getName());
                    try (InputStream in = zip.getInputStream(entry);
                         OutputStream os = new FileOutputStream(out)) {
                        byte[] buf = new byte[8192];
                        int n;
                        while ((n = in.read(buf)) != -1) os.write(buf, 0, n);
                    }
                    out.deleteOnExit();
                    return out;
                }
            }
            return null;
        }
    }
}

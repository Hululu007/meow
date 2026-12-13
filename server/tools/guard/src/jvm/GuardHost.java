package jvm;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Base64;

/**
 * 加固壳载荷的宿主桥。
 *
 * <p>壳载荷不会按名字找 {@code decrypt}，而是反射
 * {@code InitOrigin.i.getDeclaredMethod(<7 个 U+0AB5>, String.class)}。
 * 手机端由 lib*guard.so 的 RegisterNatives 把实现注册到壳的 DexNative；
 * 桌面端没有 ARM so，必须给 {@code InitOrigin.i} 一个同名方法的宿主类，
 * 否则 {@code SC.KJ} 直接 NPE，所有加密 ext / 加密字符串都拿不到明文。
 *
 * <p>解密优先走 {@link GuardCryptoMain}（unidbg 调壳 DexNative.decrypt）；
 * 服务不可用时返回原值，至少不让站点初始化因为 NPE 整体失败。
 */
public final class GuardHost {

    private static Process process;
    private static BufferedWriter out;
    private static BufferedReader in;
    private static boolean failed;

    private GuardHost() {
    }

    public static String decrypt(String s) {
        if (s == null) return null;
        String plain = shellDecrypt(s);
        return plain != null ? plain : s;
    }

    public static String encrypt(String s) {
        return s;
    }

    public static String native_ting_md5(String s) {
        if (s == null) return null;
        try {
            MessageDigest md = MessageDigest.getInstance("MD5");
            byte[] d = md.digest(s.getBytes(StandardCharsets.UTF_8));
            StringBuilder sb = new StringBuilder();
            for (byte b : d) sb.append(String.format("%02x", b & 0xff));
            return sb.toString();
        } catch (Throwable t) {
            return s;
        }
    }

    public static int[] calcResult(int[] arr) {
        return arr;
    }

    /**
     * 载荷反射用的混淆名：7 个 U+0AB5（GUJARATI LETTER VA）。
     * 用 Unicode 转义写，避免源码文件编码在不同机器上把标识符弄坏。
     */
    @SuppressWarnings("checkstyle:MethodName")
    public static String \u0AB5\u0AB5\u0AB5\u0AB5\u0AB5\u0AB5\u0AB5(String s) {
        return decrypt(s);
    }

    private static synchronized String shellDecrypt(String s) {
        if (failed) return null;
        if (!ensure()) return null;
        try {
            out.write("DECRYPT\t" + Base64.getEncoder().encodeToString(
                    s.getBytes(StandardCharsets.UTF_8)) + "\n");
            out.flush();
            String line = in.readLine();
            if (line == null) throw new IllegalStateException("service closed");
            if (line.startsWith("OK\t")) {
                return new String(Base64.getDecoder().decode(line.substring(3)), StandardCharsets.UTF_8);
            }
            if ("NIL".equals(line)) return null;
            throw new IllegalStateException(line);
        } catch (Throwable t) {
            System.out.println("[guard-host] decrypt failed: " + t);
            close();
            failed = true;
            return null;
        }
    }

    private static boolean ensure() {
        if (process != null && process.isAlive() && out != null && in != null) return true;
        close();
        String shell = System.getProperty("meow.guard.shell");
        if (shell == null || shell.trim().isEmpty()) return false;
        File jar = new File(shell);
        if (!jar.isFile()) return false;
        try {
            String java = new File(System.getProperty("java.home"), "bin/java").getAbsolutePath();
            ProcessBuilder pb = new ProcessBuilder(java, "-Dfile.encoding=UTF-8",
                    "-cp", System.getProperty("java.class.path"),
                    "jvm.GuardCryptoMain", jar.getAbsolutePath(), "--serve");
            pb.redirectErrorStream(true);
            process = pb.start();
            in = new BufferedReader(new InputStreamReader(process.getInputStream(), StandardCharsets.UTF_8));
            out = new BufferedWriter(new OutputStreamWriter(process.getOutputStream(), StandardCharsets.UTF_8));
            long deadline = System.currentTimeMillis() + 60_000;
            while (System.currentTimeMillis() < deadline) {
                String line = in.readLine();
                if (line == null) break;
                if ("READY".equals(line.trim())) {
                    System.out.println("[guard-host] native decrypt service ready");
                    return true;
                }
            }
            close();
            return false;
        } catch (Throwable t) {
            System.out.println("[guard-host] service start failed: " + t);
            close();
            return false;
        }
    }

    private static void close() {
        try {
            if (out != null) out.close();
        } catch (Throwable ignored) {
        }
        try {
            if (in != null) in.close();
        } catch (Throwable ignored) {
        }
        try {
            if (process != null) process.destroyForcibly();
        } catch (Throwable ignored) {
        }
        process = null;
        out = null;
        in = null;
    }
}

package com.meow.tv;

import android.content.Context;

import java.io.File;
import java.io.FileOutputStream;
import java.nio.charset.StandardCharsets;

/**
 * 跨进程共享的轻量事件日志（2026-12-01）。
 *
 * <p><b>为什么需要它</b>：主进程（WebView）、`:spider`（网关）、`:node`
 * （弹幕运行时）各有自己的日志；投影仪拿不到 logcat，诊断中心又只连当前后端，
 * 于是「网关忽然没了 / node 退出」在页面里完全不可见。这里让各进程把
 * **生命周期与关键失败**追加到同一个文件，主进程通过 TvBridge 读尾巴，
 * 日志页/AI 面板就能看到整条时间线。
 *
 * <p>只记关键事件（启动/停止/崩溃/失败），不替代各进程自己的详细日志；
 * 单行写入、超过 256KB 直接重建，避免占空间。
 */
public final class ProcessLog {

    private static final String DIR = "logs";
    private static final String FILE = "process.log";
    private static final long MAX_BYTES = 256L * 1024;

    private ProcessLog() {
    }

    /** 追加一行：`毫秒|级别|tag|正文`；正文里的换行压成 ⏎。 */
    public static synchronized void append(Context ctx, String level, String tag, String msg) {
        if (ctx == null) return;
        try {
            File dir = new File(ctx.getFilesDir(), DIR);
            if (!dir.isDirectory() && !dir.mkdirs()) return;
            File f = new File(dir, FILE);
            if (f.length() > MAX_BYTES) {
                // 超限直接重建：跨进程日志是"最近现场"，不做历史归档
                //noinspection ResultOfMethodCallIgnored
                f.delete();
            }
            String text = String.valueOf(msg == null ? "" : msg)
                    .replace("\r", " ")
                    .replace("\n", " ⏎ ");
            String line = System.currentTimeMillis() + "|"
                    + (level == null ? "info" : level) + "|"
                    + (tag == null ? "app" : tag) + "|" + text + "\n";
            try (FileOutputStream out = new FileOutputStream(f, true)) {
                out.write(line.getBytes(StandardCharsets.UTF_8));
            }
        } catch (Throwable ignored) {
            // 日志失败不影响功能
        }
    }

    /** 读最后 maxLines 行；文件不存在/读失败返回空串。 */
    public static synchronized String tail(Context ctx, int maxLines) {
        if (ctx == null || maxLines <= 0) return "";
        try {
            File f = new File(new File(ctx.getFilesDir(), DIR), FILE);
            if (!f.isFile() || f.length() == 0) return "";
            byte[] all;
            try (java.io.FileInputStream in = new java.io.FileInputStream(f)) {
                all = new byte[(int) Math.min(f.length(), MAX_BYTES)];
                int off = 0;
                while (off < all.length) {
                    int n = in.read(all, off, all.length - off);
                    if (n <= 0) break;
                    off += n;
                }
                if (off < all.length) {
                    byte[] cut = new byte[off];
                    System.arraycopy(all, 0, cut, 0, off);
                    all = cut;
                }
            }
            String s = new String(all, StandardCharsets.UTF_8);
            String[] lines = s.split("\n");
            int start = Math.max(0, lines.length - maxLines);
            StringBuilder sb = new StringBuilder(4096);
            for (int i = start; i < lines.length; i++) {
                if (lines[i].isEmpty()) continue;
                sb.append(lines[i]).append('\n');
            }
            return sb.toString();
        } catch (Throwable t) {
            return "";
        }
    }
}

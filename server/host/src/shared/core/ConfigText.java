package core;

import java.net.IDN;
import java.nio.charset.StandardCharsets;
import java.util.Base64;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 配置文本的跨端预处理（JVM 与 Android 共用）。
 *
 * <p>为什么放在 shared：PC 后端的 {@code ApiServer.fetchText} 与 TV 壳的
 * {@code TvBridge.fetch} 是两套 HTTP 栈，但“中文域名、2423、base64 伪装”
 * 是配置格式本身的事，不应该各写一份。这里只做纯字符串/加密处理，不发请求。
 */
public final class ConfigText {

    private static final Pattern BASE64_PREFIX =
            Pattern.compile("^[A-Za-z0-9]{8}\\*\\*(.+)$", Pattern.DOTALL);

    private ConfigText() {
    }

    /**
     * Unicode 域名 → punycode；同时把 path/query 里的非 ASCII 转成 %XX。
     *
     * <p>★ 2026-12-07 实测（肥猫多仓 `https://6296.kstore.vip/多仓`）：
     * Java 的 HttpURLConnection 不会替我们编码路径，中文 path 直接进请求行
     * 会被拒掉，后端报 `502 fetch failed: .../多仓`；而 Fongmi 的 OkHttp 会
     * 自动 percent-encode，于是同一个地址「影视能用、猫窝连探测都失败」。
     * 域名必须 IDN、路径必须 percent-encode，两件事都收在这里
     * （所有抓取入口都走 idnUrl）。
     */
    public static String idnUrl(String url) {
        if (url == null || url.isEmpty()) return url;
        /*
         * 不用 java.net.URI：Android 的 libcore 与桌面 JDK 对 Unicode
         * authority 的接受度不完全一致；这里只解析 URI 里最小的一段
         * ——scheme://authority/path?query#fragment——既够处理配置地址，
         * 也避免重建 URL 时把 path/query 重新编码。
         */
        int scheme = url.indexOf("://");
        if (scheme <= 0) return url;
        int authStart = scheme + 3;
        int authEnd = authEnd(url, authStart);
        if (authEnd <= authStart) return url;

        String auth = url.substring(authStart, authEnd);
        String userInfo = "";
        int at = auth.lastIndexOf('@');
        if (at >= 0) {
            userInfo = auth.substring(0, at + 1);
            auth = auth.substring(at + 1);
        }
        String out = url;
        if (!auth.startsWith("[")) { // IPv6 不做 IDN，但下面仍要编码 path
            String host = auth;
            String port = "";
            int colon = auth.lastIndexOf(':');
            if (colon > 0) {
                boolean digits = true;
                for (int i = colon + 1; i < auth.length(); i++) {
                    if (!Character.isDigit(auth.charAt(i))) {
                        digits = false;
                        break;
                    }
                }
                if (digits) {
                    host = auth.substring(0, colon);
                    port = auth.substring(colon);
                }
            }
            if (!host.isEmpty()) {
                try {
                    String ascii = IDN.toASCII(host);
                    if (!ascii.equalsIgnoreCase(host)) {
                        out = url.substring(0, authStart) + userInfo + ascii + port
                                + url.substring(authEnd);
                    }
                } catch (Throwable ignored) {
                }
            }
        }
        int outAuthEnd = authEnd(out, authStart);
        if (outAuthEnd <= authStart) return out;
        return out.substring(0, outAuthEnd) + encodeTail(out.substring(outAuthEnd));
    }

    private static int authEnd(String s, int from) {
        for (int i = from; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '/' || c == '?' || c == '#') return i;
        }
        return s.length();
    }

    /**
     * path/query/fragment 编码：非 ASCII 与空格等非法字符 → UTF-8 %XX。
     * 已有的 %XX 原样保留（否则二次编码会把 %E5 变成 %25E5）。
     */
    private static String encodeTail(String s) {
        StringBuilder sb = new StringBuilder(s.length() + 16);
        for (int i = 0; i < s.length(); ) {
            char c = s.charAt(i);
            if (c == '%' && i + 2 < s.length() && isHex(s.charAt(i + 1)) && isHex(s.charAt(i + 2))) {
                sb.append(s, i, i + 3);
                i += 3;
                continue;
            }
            boolean bad = c <= 0x20 || c >= 0x7F || "\"<>\\^`{|}".indexOf(c) >= 0;
            if (!bad) {
                sb.append(c);
                i++;
                continue;
            }
            int cp = s.codePointAt(i);
            byte[] bytes = new String(Character.toChars(cp)).getBytes(StandardCharsets.UTF_8);
            for (byte b : bytes) {
                sb.append('%');
                sb.append(Character.toUpperCase(Character.forDigit((b >> 4) & 0xF, 16)));
                sb.append(Character.toUpperCase(Character.forDigit(b & 0xF, 16)));
            }
            i += Character.charCount(cp);
        }
        return sb.toString();
    }

    private static boolean isHex(char c) {
        return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F');
    }


    /** 解 2423 Hex+AES / 8 位前缀 + ** base64；不认识的原文返回。 */
    public static String decode(String raw) {
        if (raw == null) return null;
        String s = raw.trim();
        if (s.startsWith("2423")) {
            try {
                return cbc(s.replaceAll("\\s+", ""));
            } catch (Throwable ignored) {
                return raw;
            }
        }
        Matcher m = BASE64_PREFIX.matcher(s);
        if (m.find()) {
            try {
                byte[] b = Base64.getDecoder().decode(m.group(1).replaceAll("\\s+", ""));
                return new String(b, StandardCharsets.UTF_8);
            } catch (Throwable ignored) {
            }
        }
        return raw;
    }

    public static boolean looksJson(String s) {
        if (s == null) return false;
        String t = s.trim();
        if (t.startsWith("\uFEFF")) t = t.substring(1).trim();
        return t.startsWith("{") || t.startsWith("[");
    }

    private static String cbc(String hex) throws Exception {
        byte[] head = hex2byte(hex);
        String decoded = new String(head, StandardCharsets.UTF_8).toLowerCase(Locale.ROOT);
        int a = decoded.indexOf("$#");
        int b = decoded.indexOf("#$");
        if (a < 0 || b <= a + 2) throw new IllegalArgumentException("2423 markers");
        String key = pad16(decoded.substring(a + 2, b));
        String iv = pad16(decoded.substring(decoded.length() - 13));
        int marker = hex.indexOf("2324");
        if (marker < 0 || hex.length() <= marker + 4 + 26) {
            throw new IllegalArgumentException("2423 payload");
        }
        byte[] payload = hex2byte(hex.substring(marker + 4, hex.length() - 26));
        javax.crypto.Cipher c = javax.crypto.Cipher.getInstance("AES/CBC/PKCS5Padding");
        c.init(javax.crypto.Cipher.DECRYPT_MODE,
                new javax.crypto.spec.SecretKeySpec(key.getBytes(StandardCharsets.UTF_8), "AES"),
                new javax.crypto.spec.IvParameterSpec(iv.getBytes(StandardCharsets.UTF_8)));
        return new String(c.doFinal(payload), StandardCharsets.UTF_8);
    }

    private static String pad16(String s) {
        return s + "0000000000000000".substring(s.length());
    }

    private static byte[] hex2byte(String s) {
        if (s.length() % 2 != 0) throw new IllegalArgumentException("odd hex");
        byte[] out = new byte[s.length() / 2];
        for (int i = 0; i < out.length; i++) {
            out[i] = (byte) Integer.parseInt(s.substring(i * 2, i * 2 + 2), 16);
        }
        return out;
    }
}

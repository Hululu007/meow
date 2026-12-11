package com.meow.tv.js;

import android.util.Log;

import com.fongmi.quickjs.QuickJS;

import org.json.JSONObject;

import java.io.IOException;
import java.util.Iterator;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.TimeUnit;

import okhttp3.MediaType;
import okhttp3.OkHttpClient;
import okhttp3.Request;
import okhttp3.RequestBody;
import okhttp3.Response;
import okhttp3.ResponseBody;

/**
 * TV 端内置的 JS 源加载器（QuickJS）。
 *
 * <p><b>方言：两种都认</b>（2026-11-27 补全）——
 * `spider.__jsEvalReturn()`（vbox / Fongmi，源包主流）与全局 `__JS_SPIDER__`
 * （CatVod / drpy 标准）。判据顺序与 `server/drpy/host.js` 一致，保证同一份
 * .js 源在 TV 与 PC/fpk/Docker 上行为相同。以前只认 vbox，纯 CatVod 形态的源
 * 在 TV 上一律报"不是 vbox 方言"。
 * 与 Fongmi 的 `export default class extends Spider`（ES module）仍不是一回事；
 * 但常用宿主能力（pdfh/pdfa/pd、md5X/aesX/desX/rsaX、base64、req buffer）
 * 已经用 `assets/js/lib/compat.js` + 两个 Java 原语类（Parser/Crypto）补齐，
 * 没有搬 Fongmi 整套 quickjs 模块。
 *
 * <p><b>宿主注入</b>：
 * <ul>
 *   <li>`print(...)` / `req(url, opts)` — 日志与同步 HTTP</li>
 *   <li>`compat.js` 定义的 Fongmi 全局（joinUrl/getProxy/base64/md5X/…）</li>
 *   <li>`__pdfh/__pdfa/__pd/__md5/__aesX/__desX/__rsaX` — Java 原语，不直接暴露给脚本</li>
 * </ul>
 * 脚本里的 `fetch` 是它们自己定义的函数（内部调 req），不是宿主注入。
 *
 * <p><b>为什么 req 用同步 bind 而不是 bindAsync</b>：这些脚本写的是
 * `var resp = req(url); resp.content`，没有 await。QuickJS 的 owner 线程在
 * 等 Java 返回，Java 里做 OkHttp 的 execute()（不再回调 JS），不会死锁。
 *
 * <p><b>能力边界</b>：常用 Fongmi 全局（pdfh/pdfa/pd、md5X/aesX/desX/rsaX、
 * base64、req buffer）由 Java 原语 + `assets/js/lib/compat.js` 提供；需要
 * 模块系统（`import x from ...` / cheerio / drpy2 / npm）的源在 `init` 阶段
 * 会被识别为 `needsNode`，后端改发 node 载荷里的 drpy；没装 Node 时给出
 * 可操作提示，不再静默返回空数据。
 */
public final class QuickJsSpider {

    private static final String TAG = "MeowJs";
    private static final long DEFAULT_TIMEOUT_MS = 20_000;
    /** 脚本/兼容层 eval 的超时；单次 action 调用用 DEFAULT_TIMEOUT_MS */
    private static final long EVAL_TIMEOUT_MS = 30_000;
    /** compat.js 与 assets 的路径（构建期由 deploy/scripts/sync-compat.ps1 同步） */
    private static final String COMPAT_ASSET = "js/lib/compat.js";
    /** QuickJS 内存上限（字节）：96MiB，正常源远低于它，洪泛脚本会先报 OOM */
    private static final long MEMORY_LIMIT_BYTES = 96L << 20;
    /** QuickJS 栈上限（字节）：1MiB，足够深递归的解析器，又能挡住无限递归 */
    private static final long STACK_LIMIT_BYTES = 1L << 20;
    /**
     * 已判定「必须 Node」的源，key = api + ext。
     *
     * <p>失败实例不会进 QuickJsRuntimeServer 的缓存，没有这层的话每次
     * home/category/search 都会重新下载脚本、建 QuickJS、再失败一次。
     * 配置重新导入时由 {@link #clearRuntimeCache()} 清空。
     */
    private static final Map<String, String> RUNTIME_BLOCKED = new ConcurrentHashMap<>();

    /**
     * 「该源必须 Node」的结构化异常。
     *
     * <p>QuickJsRuntimeServer 收到它会在错误 JSON 里带 {@code needsNode:true}；
     * 后端 {@code ApiServer.callScriptRuntime} 据此把请求改发 drpy（node 载荷）。
     * 以前只有一句文案，后端分不清「源没数据」和「引擎不够」，无法自动兜底。
     */
    public static final class NeedsNodeException extends IllegalStateException {
        public NeedsNodeException(String message) {
            super(message);
        }
    }

    /** 每个实例一个 client：cookie 与连接池按站点隔离，避免串味 */
    private static final OkHttpClient HTTP = new OkHttpClient.Builder()
            .connectTimeout(15, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .followRedirects(true)
            .build();

    private final String api;
    private final String siteKey;
    private final Map<String, String> cookieJar = new ConcurrentHashMap<>();

    private QuickJS ctx;
    private volatile boolean closed;
    private String userAgent;
    /** 站点 ext 原文，dispatch 里按 playArgOrder 决定播放参数顺序 */
    private String ext = "";

    public QuickJsSpider(String siteKey, String api) {
        this.siteKey = siteKey;
        this.api = api;
    }

    /** 下载并执行脚本。`extend` 原样作为 init 的第一个参数（多数源不用）。 */
    public void init(String extend) throws Exception {
        this.ext = extend == null ? "" : extend;
        // 上次已判定必须 Node：直接失败，不再下载/建上下文
        String blocked = RUNTIME_BLOCKED.get(cacheKey());
        if (blocked != null) throw new NeedsNodeException(blocked);
        String source = download(api);
        if (source == null || source.isEmpty()) {
            throw new IOException("脚本下载失败或为空: " + api);
        }
        boolean needCrypto = source.contains("CryptoJS") || source.contains("crypto-js");
        ctx = new QuickJS(() -> System.loadLibrary("quickjs-wrapper"));
        try {
            /*
             * 内存/栈限额：参数是 JS_SetMemoryLimit / JS_SetMaxStackSize 的字节数。
             * 不设限额时一个死循环式的 JSON 拼接就能把 :spider 吃到 dalvik 上限
             * （实测设备 dalvikHeapLimitMB=192），网关进程被 LMK 杀掉后表现为
             * "源没数据"，用户看不出根因。
             *
             * 96MiB 是给正常源的余量：单页 HTML/JSON 通常 <2MiB，压缩后的
             * 播放列表更小；真撞上限说明源自己在做内存洪泛，该失败就该报错。
             * 失败只记日志不阻断 init——限额是保护，不是功能前提。
             */
            try {
                ctx.setLimits(MEMORY_LIMIT_BYTES, STACK_LIMIT_BYTES).get(5, TimeUnit.SECONDS);
            } catch (Throwable t) {
                Log.w(TAG, "setLimits ignored: " + t);
            }
            // bind 要在 owner 线程跑，但 bind() 内部会 submit；逐个 join 保证顺序
            ctx.bind("print", args -> {
                Log.i(TAG, joinArgs(args));
                return null;
            }).join();
            ctx.bind("req", args -> {
                String url = args.length > 0 ? String.valueOf(args[0]) : "";
                Object opts = args.length > 1 ? args[1] : null;
                return req(url, opts);
            }).join();
            // 脚本可能读的配置全局（vbox 注入约定，缺了也不报错）
            ctx.bind("__meow_siteKey", args -> siteKey).join();
            installCompat();
            /*
             * 能力探测：在 eval 源之前判定它需不需要模块系统。
             * 判定规则收在 compat.js（与 Node 共用），这里只消费结果。
             * 以前 QuickJS 会硬跑然后在缺全局时静默返空，用户看到的是
             * “源没数据”，查不出原因。
             */
            checkRuntime(source);
            source = preprocessSource(source);
            /*
             * CryptoJS：QuickJS 没有 assets:// 模块加载器，preprocessSource 已把
             * `import 'assets://js/lib/crypto-js.js'` 剥掉；这里按需把同一份源码
             * eval 成全局 CryptoJS（官方 UMD，会挂到 globalThis）。读不到只影响
             * 需要 AES 解密的封面代理，不影响列表/搜索/播放。
             */
            if (needCrypto) {
                String crypto = QuickJsRuntimeServer.assetText("js/lib/crypto-js.js");
                if (!crypto.isEmpty()) {
                    try {
                        ctx.evaluateTimed(EVAL_TIMEOUT_MS, crypto, api + "#cryptojs").get();
                    } catch (Throwable t) {
                        Log.w(TAG, "crypto-js load failed: " + t);
                    }
                }
            }

            ctx.evaluateTimed(EVAL_TIMEOUT_MS, source, api).get();
            /*
             * 取出导出对象，挂到全局 __meow 上，后续调用都走它。
             *
             * ★ 三种方言都要认（2026-12-10 P0 补第三种）：
             *   · CatVod / drpy 标准：执行后得到全局 `__JS_SPIDER__`
             *   · vbox / Fongmi：顶层 `var spider = { __jsEvalReturn(){...} }`
             *   · ESM：`export default {...}`（preprocessSource 已转成 module.exports）
             */
            final String EXPORT_EXPR =
                    "(function(){"
                            + "if (typeof __JS_SPIDER__ !== 'undefined' && __JS_SPIDER__) return __JS_SPIDER__;"
                            + "if (typeof module !== 'undefined' && module.exports && Object.keys(module.exports).length) return module.exports;"
                            + "if (typeof spider !== 'undefined' && spider && typeof spider.__jsEvalReturn === 'function') return spider.__jsEvalReturn();"
                            + "if (typeof __jsEvalReturn === 'function') return __jsEvalReturn();"
                            + "return null"
                            + "})()";
            Object exported = ctx.evaluateTimed(EVAL_TIMEOUT_MS, EXPORT_EXPR, api + "#export").get();
            if (exported == null) {
                throw new IllegalStateException(
                        "脚本没有导出 __JS_SPIDER__ / module.exports / spider.__jsEvalReturn()，不是可识别的 JS 方言");
            }
            ctx.evaluate("var __meow = " + EXPORT_EXPR, api + "#bind").get();
            /*
             * init 必须在 normalize 之前：脚本的 init 通常把 ext 写到 this 上，
             * 适配层的方法要用原对象作 this 才能读到。
             */
            try {
                ctx.evaluateTimed(DEFAULT_TIMEOUT_MS,
                        "if(__meow && typeof __meow.init === 'function')__meow.init("
                                + org.json.JSONObject.quote(ext) + ");",
                        api + "#init").get();
            } catch (Throwable t) {
                Log.w(TAG, "spider init failed: " + t);
            }
            // P0 方言归一：实现收在 compat.js（与 drpy host.normalizeSpider 同一份）
            ctx.evaluate("__meow = __meowCompat.normalizeSpider(__meow)", api + "#normalize").get();
        } catch (Exception e) {
            // 初始化失败不留半活的上下文：调用方会重建实例
            destroy();
            throw e;
        }
    }

    /**
     * eval compat.js 并注入宿主原语。
     *
     * <p>Java 里**不再写任何 JS 逻辑**：全局名、别名、编码、加密签名都在
     * compat.js，这里只提供 pdfh/pdfa/pd、md5、AES/DES/RSA 的 Java 实现。
     * 这样 TV 与 Node 的兼容层只有一份，不会再出现“P0 改两处”的漂移。
     */
    private void installCompat() throws Exception {
        String compat = QuickJsRuntimeServer.assetText(COMPAT_ASSET);
        if (compat == null || compat.isEmpty()) {
            throw new IllegalStateException("缺少 " + COMPAT_ASSET + "（构建前先跑 deploy/scripts/sync-compat.ps1）");
        }
        ctx.evaluateTimed(EVAL_TIMEOUT_MS, compat, api + "#compat").get();
        Parser parser = new Parser();
        ctx.bind("__pdfh", args -> parser.parseDomForUrl(str(args, 0), str(args, 1), "")).join();
        ctx.bind("__pdfa", args ->
                new QuickJS.Json(jsonArray(parser.parseDomForArray(str(args, 0), str(args, 1))))).join();
        ctx.bind("__pd", args -> parser.parseDomForUrl(str(args, 0), str(args, 1), str(args, 2))).join();
        ctx.bind("__md5", args -> Crypto.md5(str(args, 0))).join();
        ctx.bind("__aesX", args -> Crypto.aes(
                str(args, 0), bool(args, 1), str(args, 2), bool(args, 3), str(args, 4), str(args, 5), bool(args, 6))).join();
        ctx.bind("__desX", args -> Crypto.des(
                str(args, 0), bool(args, 1), str(args, 2), bool(args, 3), str(args, 4), str(args, 5), bool(args, 6))).join();
        ctx.bind("__rsaX", args -> Crypto.rsa(
                str(args, 0), bool(args, 1), bool(args, 2), str(args, 3), bool(args, 4), str(args, 5), bool(args, 6))).join();
        ctx.evaluateTimed(EVAL_TIMEOUT_MS,
                "__meowCompat.install(null,{pdfh:__pdfh,pdfa:__pdfa,pd:__pd,md5:__md5,"
                        + "aes:__aesX,des:__desX,rsa:__rsaX});"
                        + "req=__meowCompat.wrapReq(req);",
                api + "#compat-install").get();
    }

    /**
     * 按 compat.detectRuntime 的判定决定能不能在本机 QuickJS 跑。
     *
     * <p>ext 里的 `runtime` 可以强制覆盖（排查用）：
     *   - `quickjs`：无视探测，硬跑（缺能力会在脚本里显式报错）
     *   - `node`：交给 Node 通道（后端收到 needsNode 后改发 drpy）
     */
    private void checkRuntime(String source) throws Exception {
        Object raw = ctx.evaluate(
                "JSON.stringify(__meowCompat.detectRuntime(" + org.json.JSONObject.quote(source) + "))",
                api + "#detect").get();
        String runtime = "";
        String reason = "";
        try {
            org.json.JSONObject v = new org.json.JSONObject(raw == null ? "{}" : String.valueOf(raw));
            runtime = v.optString("runtime", "");
            reason = v.optString("reason", "");
        } catch (Exception ignored) {
            /* 探测失败不阻断：按旧行为继续跑 */
        }
        String forced = runtimeOverride();
        if ("node".equals(forced)) {
            throw block("该源在 ext 里指定了 runtime=node；需要 Node 运行时（设置→本机插件 安装并启动）");
        }
        if ("node".equals(runtime) && !"quickjs".equals(forced)) {
            throw block(
                    "该源依赖模块系统（" + (reason.isEmpty() ? "esm/npm" : reason) + "），QuickJS 无法执行；"
                            + "请到 设置→本机插件 安装并启动 Node 运行时");
        }
    }

    /** 记录「必须 Node」并返回异常，供 init 缓存后直接失败 */
    private NeedsNodeException block(String message) {
        RUNTIME_BLOCKED.put(cacheKey(), message);
        return new NeedsNodeException(message);
    }

    private String cacheKey() {
        return api + "\n" + ext;
    }

    /** 配置重新导入时清空探测缓存（脚本/站点 ext 可能都变了） */
    public static void clearRuntimeCache() {
        RUNTIME_BLOCKED.clear();
    }

    /** 站点 ext 里的 runtime 覆盖（不写或解析失败都返回空串） */
    private String runtimeOverride() {
        if (ext == null || ext.isEmpty()) return "";
        try {
            return new org.json.JSONObject(ext).optString("runtime", "");
        } catch (Exception e) {
            return "";
        }
    }

    private static String str(Object[] args, int index) {
        return args.length > index && args[index] != null ? String.valueOf(args[index]) : "";
    }

    private static boolean bool(Object[] args, int index) {
        if (args.length <= index || args[index] == null) return false;
        Object v = args[index];
        if (v instanceof Boolean b) return b;
        String s = String.valueOf(v);
        return "true".equalsIgnoreCase(s) || "1".equals(s);
    }

    private static String jsonArray(java.util.List<String> items) {
        org.json.JSONArray arr = new org.json.JSONArray();
        for (String item : items) arr.put(item == null ? "" : item);
        return arr.toString();
    }

    /**
     * QuickJS 没有模块加载器，也没有 ESM 支持；这里做 P0 的最小预处理。
     *
     * <p>只剥**纯副作用 import**（`import 'assets://...'` / `import 'http...'`）：
     * 目标脚本用它拿 CryptoJS，剥掉只影响加密封面代理，不影响列表/搜索/播放。
     * 带绑定的 `import x from ...` 不剥（会让脚本在真正用到 x 时更早报错，便于定位）。
     *
     * <p>`export default {...}` 转成 `module.exports = {...}`，并补上 module/exports；
     * 新式 `export default class extends Spider` 仍然不支持（会在执行时明确报错）。
     */
    private static String preprocessSource(String source) {
        String s = source == null ? "" : source;
        s = s.replaceAll(
                "(?m)^[ \\t]*import\\s+['\"][^'\"]+['\"]\\s*;?[ \\t]*\\r?\\n?", "");
        if (s.contains("export default")) {
            s = s.replaceFirst("\\bexport\\s+default\\s+", "module.exports = ");
            s = "var module={exports:{}};var exports=module.exports;\n" + s;
        }
        return s;
    }

    public String homeContent(boolean filter) throws Exception {
        return callJson("homeContent", String.valueOf(filter));
    }

    /**
     * 按 drpy 的 action 契约分派（协议与 `server/drpy/worker.js` 的 dispatch 逐条对齐）。
     *
     * <p>参数名两套都认：`tid`/`id`、`pg`/`page`、`wd`/`key`。drpy 那边就是这么写的，
     * 我们的后端也按这套发，端上再猜一次只会不一致。
     *
     * @return JSON 字符串；action 不认识或脚本没实现该方法时返回 `{}`
     */
    public String dispatch(String action, JSONObject b) throws Exception {
        JSONObject body = b == null ? new JSONObject() : b;
        switch (action) {
            case "home":
                return callJson("homeContent", "false");
            case "category":
                return callJson("categoryContent",
                        JSONObject.quote(body.optString("tid", body.optString("id", ""))),
                        JSONObject.quote(body.optString("pg", body.optString("page", "1"))),
                        String.valueOf(body.optBoolean("filter", false)),
                        "{}");
            case "detail": {
                org.json.JSONArray ids = body.optJSONArray("ids");
                if (ids == null) {
                    ids = new org.json.JSONArray();
                    ids.put(body.optString("id", ""));
                }
                return callJson("detailContent", ids.toString());
            }
            case "search":
                return callJson("searchContent",
                        JSONObject.quote(body.optString("wd", body.optString("key", ""))),
                        String.valueOf(body.optBoolean("quick", false)));
            case "play": {
                String flag = body.optString("flag", "");
                String id = body.optString("id", "");
                if (playArgOrderIsVbox()) {
                    // vbox 方言：playerContent(vodId, sourceName, episodeId)
                    return callJson("playerContent",
                            JSONObject.quote(id), JSONObject.quote(flag), JSONObject.quote(id));
                }
                return callJson("playerContent",
                        JSONObject.quote(flag), JSONObject.quote(id),
                        body.optJSONArray("vipFlags") == null ? "[]" : body.optJSONArray("vipFlags").toString());
            }
            default:
                return null;
        }
    }

    /** 与 worker.js 同判据：站点 ext 显式写 `{"playArgOrder":"vbox"}` 才换序，不猜 */
    private boolean playArgOrderIsVbox() {
        if (ext == null || ext.isEmpty()) return false;
        try {
            JSONObject e = new JSONObject(ext);
            return "vbox".equals(e.optString("playArgOrder", ""));
        } catch (Exception ignored) {
            return false;
        }
    }

    public String categoryContent(String tid, String pg, boolean filter, Map<String, String> extend) throws Exception {
        return callJson("categoryContent", JSONObject.quote(tid), JSONObject.quote(pg),
                String.valueOf(filter), new JSONObject(extend == null ? new java.util.HashMap<>() : extend).toString());
    }

    public String detailContent(java.util.List<String> ids) throws Exception {
        StringBuilder arr = new StringBuilder("[");
        for (int i = 0; i < ids.size(); i++) {
            if (i > 0) arr.append(',');
            arr.append(JSONObject.quote(ids.get(i)));
        }
        arr.append(']');
        return callJson("detailContent", arr.toString());
    }

    public String searchContent(String key, boolean quick) throws Exception {
        return callJson("searchContent", JSONObject.quote(key), String.valueOf(quick));
    }

    public String playerContent(String flag, String id, java.util.List<String> vipFlags) throws Exception {
        return callJson("playerContent", JSONObject.quote(flag), JSONObject.quote(id), "[]");
    }

    /**
     * 调 `__meow.<method>(args...)` 并把返回值 JSON.stringify 出来。
     *
     * <p>不用 `QuickJS.reference` 是因为参数要经过 Java→JS 的类型映射，
     * 而我们的参数只有字符串/布尔/数字，直接拼（字符串走 JSONObject.quote 转义）
     * 更可预测，出问题时的堆栈也直白。
     */
    private String callJson(String method, String... args) throws Exception {
        if (closed) throw new IllegalStateException("spider 已关闭");
        StringBuilder expr = new StringBuilder("(function(){")
                .append("if (!__meow || typeof __meow.").append(method).append(" !== 'function') return null;")
                .append("var r = __meow.").append(method).append('(');
        for (int i = 0; i < args.length; i++) {
            if (i > 0) expr.append(',');
            expr.append(args[i]);
        }
        expr.append(");")
                .append("if (r === null || r === undefined) return null;")
                .append("return typeof r === 'string' ? r : JSON.stringify(r)")
                .append("})()");
        Object out = ctx.evaluateTimed(DEFAULT_TIMEOUT_MS, expr.toString(), api + "#" + method).get();
        return out == null ? null : String.valueOf(out);
    }

    public synchronized void destroy() {
        if (closed) return;
        closed = true;
        try {
            if (ctx != null) ctx.close();
        } catch (Throwable t) {
            Log.w(TAG, "close quickjs: " + t);
        } finally {
            ctx = null;
        }
    }

    // ── HTTP ────────────────────────────────────────────────────────────

    /**
     * 同步 HTTP，返回 `{ok,status,content,headers}`。
     *
     * <p>options 兼容两种写法（14 个源里都出现过）：
     * `{method, headers, data}` / `{method, headers, body, timeout}`。
     * `data` 与 `body` 等价——vbox 用 data，部分源写 body。
     *
     * <p>`buffer: true` 时返回 `{__meowBuffer: <base64>}`，由 compat 的
     * `wrapReq` 解成 Uint8Array。为什么不直接返回 byte[]：quickjs-wrapper 的
     * bind 返回类型没有公开的 ArrayBuffer 映射（BufferLease 是 JS→Java 方向），
     * base64 是唯一稳定可用的桥；图片/字节源的数据量（百 KB 级）可接受。
     */
    private Object req(String url, Object opts) {
        JSONObject out = new JSONObject();
        int bufferMode = 0;
        try {
            String method = "GET";
            String body = null;
            JSONObject headers = null;
            int timeoutMs = (int) DEFAULT_TIMEOUT_MS;
            if (opts instanceof JSONObject o) {
                method = o.optString("method", o.optString("type", "GET")).toUpperCase();
                headers = o.optJSONObject("headers");
                body = o.has("data") ? o.optString("data", null)
                        : (o.has("body") ? o.optString("body", null) : null);
                timeoutMs = o.optInt("timeout", (int) DEFAULT_TIMEOUT_MS);
                // Fongmi NetOptions：buffer 是 0..3 的整数（1=Uint8Array，3=ArrayBuffer）；
                // 兼容旧写法 true（按 1）
                if (o.has("buffer")) {
                    Object bv = o.opt("buffer");
                    if (bv instanceof Boolean) {
                        bufferMode = (Boolean) bv ? 1 : 0;
                    } else {
                        String s = String.valueOf(bv);
                        try {
                            bufferMode = Integer.parseInt(s);
                        } catch (Exception e) {
                            bufferMode = "true".equalsIgnoreCase(s) ? 1 : 0;
                        }
                        if (bufferMode < 0 || bufferMode > 3) bufferMode = 0;
                    }
                }
            }

            Request.Builder rb = new Request.Builder().url(url);
            if (headers != null) {
                for (Iterator<String> it = headers.keys(); it.hasNext(); ) {
                    String k = it.next();
                    String v = headers.optString(k, "");
                    if (k == null || k.isEmpty()) continue;
                    // Host/Content-Length 这类由 OkHttp 自己算，手填反而被拒
                    if (k.equalsIgnoreCase("host") || k.equalsIgnoreCase("content-length")) continue;
                    rb.header(k, v);
                }
            }
            String cookie = cookieJar.get(hostOf(url));
            if (cookie != null && (headers == null || !headers.has("Cookie"))) {
                rb.header("Cookie", cookie);
            }
            if (userAgent != null && (headers == null || !headers.has("User-Agent"))) {
                rb.header("User-Agent", userAgent);
            }

            RequestBody rbBody = null;
            if (body != null && !method.equals("GET") && !method.equals("HEAD")) {
                String ct = headers == null ? null : headers.optString("Content-Type", null);
                MediaType mt = MediaType.parse(ct != null ? ct : "application/x-www-form-urlencoded; charset=utf-8");
                rbBody = RequestBody.create(body, mt);
            }
            rb.method(method, rbBody);

            OkHttpClient client = HTTP.newBuilder()
                    .readTimeout(Math.max(1000, timeoutMs), TimeUnit.MILLISECONDS)
                    .build();

            try (Response resp = client.newCall(rb.build()).execute()) {
                rememberCookies(url, resp);
                ResponseBody rb2 = resp.body();
                out.put("ok", resp.isSuccessful());
                out.put("status", resp.code());
                // Fongmi/vbox 脚本常判 `r.code`（黄果等）；与 ok/status 同值
                out.put("code", resp.code());
                if (bufferMode > 0) {
                    byte[] bytes = rb2 == null ? new byte[0] : rb2.bytes();
                    out.put("__meowBuffer", android.util.Base64.encodeToString(bytes, android.util.Base64.NO_WRAP));
                    out.put("__meowBufferType", bufferMode);
                } else {
                    out.put("content", rb2 == null ? "" : rb2.string());
                }
                JSONObject hs = new JSONObject();
                for (String name : resp.headers().names()) hs.put(name, resp.header(name));
                out.put("headers", hs);
                out.put("url", resp.request().url().toString());
            }
        } catch (Throwable t) {
            Log.w(TAG, "req failed " + url + ": " + t);
            out = new JSONObject();
            try {
                out.put("ok", false);
                out.put("status", 0);
                out.put("code", 0);
                if (bufferMode > 0) {
                    out.put("__meowBuffer", "");
                    out.put("__meowBufferType", bufferMode);
                } else {
                    out.put("content", "");
                }
                out.put("error", String.valueOf(t.getMessage()));
            } catch (Exception ignored) {
            }
        }
        return new QuickJS.Json(out.toString());
    }

    private void rememberCookies(String url, Response resp) {
        String host = hostOf(url);
        StringBuilder sb = new StringBuilder();
        for (String set : resp.headers("Set-Cookie")) {
            int semi = set.indexOf(';');
            String pair = (semi > 0 ? set.substring(0, semi) : set).trim();
            if (pair.isEmpty()) continue;
            if (sb.length() > 0) sb.append("; ");
            sb.append(pair);
        }
        if (sb.length() > 0) cookieJar.put(host, sb.toString());
    }

    private static String hostOf(String url) {
        try {
            return java.net.URI.create(url).getHost();
        } catch (Exception e) {
            return url;
        }
    }

    /**
     * 取脚本源码。
     *
     * <p>两种 api 形态都要认：
     * <ul>
     *   <li>`js:<源码>` — drpy 的内联语法。本地调试、以及配置里写死小脚本时用它；
     *       不认的话 OkHttp 会抛 `Expected URL scheme 'http' or 'https' but was 'js'`
     *       （实测在 .77 上第一轮就是这个错）。</li>
     *   <li>http(s) URL — 正常下载。</li>
     * </ul>
     */
    private String download(String url) throws IOException {
        if (url.startsWith("js:")) return url.substring(3);
        Request req = new Request.Builder().url(url).build();
        try (Response resp = HTTP.newCall(req).execute()) {
            if (!resp.isSuccessful()) throw new IOException("HTTP " + resp.code() + " " + url);
            ResponseBody b = resp.body();
            return b == null ? "" : b.string();
        }
    }

    /** 脚本里 `req` 的 UA 默认值：多数源自己带 UA，这里只做兜底 */
    public void setUserAgent(String ua) {
        this.userAgent = ua;
    }

    private static String joinArgs(Object[] args) {
        StringBuilder sb = new StringBuilder();
        for (Object a : args) {
            if (sb.length() > 0) sb.append(' ');
            sb.append(a);
        }
        return sb.toString();
    }
}

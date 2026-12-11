package com.meow.tv.js;

import org.jsoup.Jsoup;
import org.jsoup.nodes.Document;
import org.jsoup.nodes.Element;
import org.jsoup.select.Elements;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.List;
import java.util.Locale;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * CatVod / Fongmi 的 `pdfh` / `pdfa` / `pd` 规则解析（jsoup 版）。
 *
 * <p>为什么移植 CatVod 的 {@code Parser} 而不是在 QuickJS 里写迷你选择器：
 * Fongmi/TVBox 的规则语法是 `div.item&&a&&href`、`:eq(n)`、`--` 排除、
 * `Text/Html/@attr` 这一整套，CatVod 的实现就是生态的事实标准；TV 已经
 * 依赖 jsoup 1.15.3，移植过来语义最接近，也比纯 JS 解析快。
 *
 * <p>来源：`research/upstream/CatVodSpider/.../js/utils/Parser.java`（170 行）
 * + `bean/Info.java` + `bean/Cache.java`。只替换了两个 Android 依赖：
 * `TextUtils` → 本文件的 {@link #join}/{@link #isEmpty}，`UriUtil.resolve`
 * → {@link #resolveUrl}（java.net.URI）。
 *
 * <p>规则里 `--` 的排除、`:eq` 的正负索引、属性 `url(...)` 提取都保持原样；
 * 不要在这里加“优化”，上游怎么解析就怎么解析。
 */
public final class Parser {

    private static final Pattern URL = Pattern.compile("url\\((.*?)\\)", Pattern.MULTILINE | Pattern.DOTALL);
    private static final Pattern NO_ADD = Pattern.compile(":eq|:lt|:gt|:first|:last|:not|:even|:odd|:has|:contains|:matches|:empty|^body$|^#");
    private static final Pattern JOIN_URL = Pattern.compile("(url|src|href|-original|-src|-play|-url|style)$|^(data-|url-|src-)", Pattern.MULTILINE | Pattern.CASE_INSENSITIVE);
    private static final Pattern SPEC_URL = Pattern.compile("^(ftp|magnet|thunder|ws):", Pattern.MULTILINE | Pattern.CASE_INSENSITIVE);

    private final Cache cache = new Cache();

    public String parseDomForUrl(String html, String rule, String addUrl) {
        Document doc = cache.getPdfh(html);
        if ("body&&Text".equals(rule) || "Text".equals(rule)) {
            return doc.text();
        } else if ("body&&Html".equals(rule) || "Html".equals(rule)) {
            return doc.html();
        }
        String option = "";
        if (rule.contains("&&")) {
            String[] rs = rule.split("&&");
            option = rs[rs.length - 1];
            List<String> excludes = new ArrayList<>(Arrays.asList(rs));
            excludes.remove(rs.length - 1);
            rule = join("&&", excludes);
        }
        rule = parseHikerToJq(rule, true);
        String[] parses = rule.split(" ");
        Elements elements = new Elements();
        for (String parse : parses) {
            elements = parseOneRule(doc, parse, elements);
            if (elements.isEmpty()) return "";
        }
        if (isEmpty(option)) return elements.outerHtml();
        if ("Text".equals(option)) {
            return elements.text();
        } else if ("Html".equals(option)) {
            return elements.html();
        } else {
            String result = "";
            for (String s : option.split("[||]")) {
                result = elements.attr(s);
                if (s.toLowerCase(Locale.ROOT).contains("style") && result.contains("url(")) {
                    Matcher m = URL.matcher(result);
                    if (m.find()) result = m.group(1);
                    result = result.replaceAll("^['|\"](.*)['|\"]$", "$1");
                }
                if (!result.isEmpty() && !addUrl.isEmpty()) {
                    if (JOIN_URL.matcher(s).find() && !SPEC_URL.matcher(result).find()) {
                        if (result.contains("http")) {
                            result = result.substring(result.indexOf("http"));
                        } else {
                            result = resolveUrl(addUrl, result);
                        }
                    }
                }
                if (!result.isEmpty()) {
                    return result;
                }
            }
            return result;
        }
    }

    public List<String> parseDomForArray(String html, String rule) {
        Document doc = cache.getPdfa(html);
        rule = parseHikerToJq(rule, false);
        String[] parses = rule.split(" ");
        Elements elements = new Elements();
        for (String parse : parses) {
            elements = parseOneRule(doc, parse, elements);
            if (elements.isEmpty()) return new ArrayList<>();
        }
        List<String> items = new ArrayList<>();
        for (Element element : elements) items.add(element.outerHtml());
        return items;
    }

    public List<String> parseDomForList(String html, String rule, String texts, String urls, String urlKey) {
        String[] parses = parseHikerToJq(rule, false).split(" ");
        Elements elements = new Elements();
        for (String parse : parses) {
            elements = parseOneRule(cache.getPdfa(html), parse, elements);
            if (elements.isEmpty()) return Collections.emptyList();
        }
        List<String> items = new ArrayList<>();
        for (Element element : elements) {
            String sub = element.outerHtml();
            items.add(parseDomForUrl(sub, texts, "").trim() + '$' + parseDomForUrl(sub, urls, urlKey));
        }
        return items;
    }

    private Elements parseOneRule(Document doc, String parse, Elements elements) {
        Info info = getParseInfo(parse);
        if (elements.isEmpty()) {
            elements = doc.select(info.rule);
        } else {
            elements = elements.select(info.rule);
        }
        if (parse.contains(":eq")) {
            if (info.index < 0) {
                elements = elements.eq(elements.size() + info.index);
            } else {
                elements = elements.eq(info.index);
            }
        }
        if (info.excludes != null && !elements.isEmpty()) {
            elements = elements.clone();
            for (String exclude : info.excludes) {
                elements.select(exclude).remove();
            }
        }
        return elements;
    }

    private Info getParseInfo(String rule) {
        Info info = new Info();
        info.rule = rule;
        if (rule.contains(":eq")) {
            String[] parts = rule.split(":");
            info.rule = parts[0];
            info.info(parts.length > 1 ? parts[1] : "");
        } else if (rule.contains("--")) {
            String[] rules = rule.split("--");
            info.excludes = new ArrayList<>(Arrays.asList(rules));
            info.excludes.remove(0);
            info.rule = rules[0];
        }
        return info;
    }

    private String parseHikerToJq(String parse, boolean first) {
        if (!parse.contains("&&")) {
            String[] split = parse.split(" ");
            Matcher m = NO_ADD.matcher(split[split.length - 1]);
            if (!m.find() && first) parse = parse + ":eq(0)";
            return parse;
        }
        String[] parses = parse.split("&&");
        List<String> items = new ArrayList<>();
        for (int i = 0; i < parses.length; i++) {
            String[] split = parses[i].split(" ");
            if (NO_ADD.matcher(split[split.length - 1]).find()) {
                items.add(parses[i]);
            } else {
                if (!first && i >= parses.length - 1) items.add(parses[i]);
                else items.add(parses[i] + ":eq(0)");
            }
        }
        return join(" ", items);
    }

    /** java.net.URI 版的 UriUtil.resolve；失败退回字符串拼接，不让一条坏 URL 抛出去 */
    private static String resolveUrl(String base, String url) {
        try {
            return java.net.URI.create(base).resolve(url).toString();
        } catch (Exception e) {
            if (base == null || base.isEmpty()) return url;
            return base.replaceAll("/+$", "") + "/" + url.replaceAll("^/+", "");
        }
    }

    private static boolean isEmpty(String s) {
        return s == null || s.isEmpty();
    }

    private static String join(String sep, List<String> items) {
        StringBuilder sb = new StringBuilder();
        for (String item : items) {
            if (sb.length() > 0) sb.append(sep);
            sb.append(item);
        }
        return sb.toString();
    }

    /** 一次解析内缓存 Document（pdfh/pdfa 各一份），与 CatVod 的 Cache 同语义 */
    private static final class Cache {
        private String pdfhHtml;
        private String pdfaHtml;
        private Document pdfhDoc;
        private Document pdfaDoc;

        Document getPdfh(String html) {
            String h = html == null ? "" : html;
            if (!h.equals(pdfhHtml)) {
                pdfhDoc = Jsoup.parse(h);
                pdfhHtml = h;
            }
            return pdfhDoc;
        }

        Document getPdfa(String html) {
            String h = html == null ? "" : html;
            if (!h.equals(pdfaHtml)) {
                pdfaDoc = Jsoup.parse(h);
                pdfaHtml = h;
            }
            return pdfaDoc;
        }
    }

    /** 单条规则的解析结果：CSS 选择器 + 可选的 :eq 索引 + -- 排除项 */
    private static final class Info {
        int index;
        String rule;
        List<String> excludes;

        void info(String pos) {
            if (rule.contains("--")) {
                String[] rules = rule.split("--");
                excludes = new ArrayList<>(Arrays.asList(rules));
                excludes.remove(0);
                rule = rules[0];
            } else if (pos.contains("--")) {
                String[] rules = pos.split("--");
                excludes = new ArrayList<>(Arrays.asList(rules));
                excludes.remove(0);
                pos = rules[0];
            }
            try {
                index = Integer.parseInt(pos.replace("eq(", "").replace(")", ""));
            } catch (Exception ignored) {
                index = 0;
            }
        }
    }
}

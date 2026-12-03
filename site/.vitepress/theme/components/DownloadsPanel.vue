<script setup lang="ts">
import { computed, onMounted } from 'vue'
import { withBase } from 'vitepress'
import { useReleaseInfo } from '../composables/useReleaseInfo'

/**
 * 下载页顶部的「最新版本 + 一键下载」。
 *
 * 版本与清单来自 useReleaseInfo（清单 + GitHub API 双路），这里只负责渲染。
 * 不写死任何版本号——直链的文件名必须和最新 release 里的资产名一致，
 * 版本落后就会 404，所以宁可显示「见 Releases」也不猜。
 */
const {
  packages,
  generatedAt,
  failed,
  version: appVersion,
  ensureLoaded,
  resolve,
} = useReleaseInfo()

const pc = computed(() => packages.value?.['meow-pc'])
const tv = computed(() => packages.value?.['meow-tv'])

function fmtSize(n?: number) {
  if (!n) return ''
  return n > 1024 * 1024
    ? `${(n / 1024 / 1024).toFixed(1)} MB`
    : `${Math.round(n / 1024)} KB`
}

// 每张卡都给真实直链：模式匹配 latest release 里的资产名（GitHub 不支持通配，
// 所以是「读出来」而不是「拼进去」），清单里有现成 url 的优先用它。
const fnosX86 = computed(() =>
  resolve(/^MeowTV_01_fnos_x86_.*\.fpk$/, (v) => `MeowTV_01_fnos_x86_${v}.fpk`),
)
const fnosArm = computed(() =>
  resolve(/^MeowTV_01_fnos_arm_.*\.fpk$/, (v) => `MeowTV_01_fnos_arm_${v}.fpk`),
)
// 全部统一走 /releases/latest/download/<资产名>：清单里的 url 是钉死某个 tag 的，
// 清单晚同步时会把用户送到旧版本；latest + 真实资产名永远是当前最新。
const tvUrl = computed(() =>
  resolve(/^MeowTV_02_tv_\d[^_]*\.apk$/, (v) => `MeowTV_02_tv_${v}.apk`),
)
const winSetup = computed(() =>
  resolve(/^MeowTV_04_win_setup_.*\.exe$/, (v) => `MeowTV_04_win_setup_${v}.exe`),
)
// 清单的 meow-pc.url 只指向安装版，便携版走模式匹配。
// ★ 兼容过渡期（2026-12-03）：1.3.17 及更早的资产叫 win_bare_*，从下一版起
//   叫 win_portable_*。两种都匹配，否则改名的首个版本之前这里 match 不到
//   真实资产、fallback 会拼出一条 404 链接。
const winBare = computed(() =>
  resolve(/^MeowTV_04_win_(?:bare|portable)_.*\.zip$/, (v) => `MeowTV_04_win_portable_${v}.zip`),
)

const macArm = computed(() =>
  resolve(/^MeowTV_05_macos_arm64_.*\.dmg$/, (v) => `MeowTV_05_macos_arm64_${v}.dmg`),
)
const macX64 = computed(() =>
  resolve(/^MeowTV_05_macos_x64_.*\.dmg$/, (v) => `MeowTV_05_macos_x64_${v}.dmg`),
)

onMounted(ensureLoaded)
</script>

<template>
  <section class="mw-dl" aria-label="最新版本下载">
    <header class="mw-dl-head">
      <div class="mw-dl-title">
        <span v-if="appVersion" class="mw-dl-ver">最新版 v{{ appVersion }}</span>
        <span v-else-if="failed" class="mw-dl-ver is-muted">实时版本暂不可用</span>
        <span v-else class="mw-dl-ver is-muted">读取版本中…</span>
        <span v-if="generatedAt" class="mw-dl-date">清单更新于 {{ generatedAt }}</span>
      </div>
      <a
        class="mw-dl-releases"
        href="https://github.com/upchr/meow/releases/latest"
        target="_blank"
        rel="noreferrer"
        >Releases ↗</a
      >
    </header>

    <!--
      防呆（2026-12-02 用户报障后补）：GitHub Release 里有 30+ 个资产，
      插件和主程序在同一个列表里，用户已经误把 TV 的 node 运行时插件当主应用装过。
      站点这里只放主程序，并明确告诉用户插件不用下——应用内按设备自动选。
    -->
    <p class="mw-dl-hint">
      这里只有主程序。Node / Python 运行时、drpy、弹幕等<strong>插件在应用内「设置」里安装</strong>，
      不需要手动下载（GitHub Release 里带 node / python / drpy 字样的都不是主程序）。
    </p>

    <div class="mw-dl-grid">
      <article class="mw-dl-card">
        <a
          class="mw-dl-cardlink"
          :href="withBase('/guide/fnos.html')"
          :aria-label="'飞牛 fnOS 安装指南'"
          tabindex="-1"
        ></a>
        <h3><span class="mw-dl-num">01</span>飞牛 fnOS</h3>
        <p class="mw-dl-file">
          MeowTV_01_fnos_x86_{{ appVersion || '<版本>' }}.fpk<br />
          MeowTV_01_fnos_arm_{{ appVersion || '<版本>' }}.fpk
        </p>
        <p class="mw-dl-meta">按架构选 · 可走 FnDepot</p>
        <div class="mw-dl-actions">
          <a class="mw-dl-btn" :href="fnosX86" target="_blank" rel="noreferrer">x86_64</a>
          <a class="mw-dl-btn is-ghost" :href="fnosArm" target="_blank" rel="noreferrer"
            >arm64</a
          >
        </div>
      </article>

      <article class="mw-dl-card">
        <a
          class="mw-dl-cardlink"
          :href="withBase('/guide/tv.html')"
          :aria-label="'Android TV / 手机 安装指南'"
          tabindex="-1"
        ></a>
        <h3><span class="mw-dl-num">02</span>Android TV · 手机</h3>
        <p class="mw-dl-file">MeowTV_02_tv_{{ appVersion || '<版本>' }}.apk</p>
        <p class="mw-dl-meta">{{ fmtSize(tv?.size) || 'release 签名 · Android 8.0+' }}</p>
        <div class="mw-dl-actions">
          <a class="mw-dl-btn" :href="tvUrl" target="_blank" rel="noreferrer">下载 APK</a>
        </div>
      </article>

      <article class="mw-dl-card">
        <a
          class="mw-dl-cardlink"
          :href="withBase('/guide/ios.html')"
          :aria-label="'iPhone / iPad 安装指南'"
          tabindex="-1"
        ></a>
        <h3><span class="mw-dl-num">03</span>iPhone / iPad</h3>
        <p class="mw-dl-file">Meow-unsigned.ipa</p>
        <p class="mw-dl-meta">固定名 · 未签名，需自签</p>
        <div class="mw-dl-actions">
          <a
            class="mw-dl-btn"
            href="https://github.com/upchr/meow/releases/latest/download/Meow-unsigned.ipa"
            target="_blank"
            rel="noreferrer"
            >下载 IPA</a
          >
        </div>
      </article>

      <article class="mw-dl-card">
        <a
          class="mw-dl-cardlink"
          :href="withBase('/guide/pc.html')"
          :aria-label="'Windows 安装指南'"
          tabindex="-1"
        ></a>
        <h3><span class="mw-dl-num">04</span>Windows</h3>
        <p class="mw-dl-file">
          MeowTV_04_win_setup_{{ appVersion || '<版本>' }}.exe<br />
          MeowTV_04_win_portable_{{ appVersion || '<版本>' }}.zip
        </p>
        <p class="mw-dl-meta">{{ fmtSize(pc?.size) || '安装版 NSIS / 免安装单文件' }}</p>
        <div class="mw-dl-actions">
          <a class="mw-dl-btn" :href="winSetup" target="_blank" rel="noreferrer"
            >安装版</a
          >
          <a class="mw-dl-btn is-ghost" :href="winBare" target="_blank" rel="noreferrer"
            >免安装</a
          >
        </div>
      </article>

      <article class="mw-dl-card">
        <a
          class="mw-dl-cardlink"
          :href="withBase('/guide/macos.html')"
          :aria-label="'macOS 安装指南'"
          tabindex="-1"
        ></a>
        <h3><span class="mw-dl-num">05</span>macOS</h3>
        <p class="mw-dl-file">
          MeowTV_05_macos_arm64_{{ appVersion || '<版本>' }}.dmg<br />
          MeowTV_05_macos_x64_{{ appVersion || '<版本>' }}.dmg
        </p>
        <p class="mw-dl-meta">未签名，右键打开</p>
        <div class="mw-dl-actions">
          <a
            class="mw-dl-btn"
            :href="macArm"
            target="_blank"
            rel="noreferrer"
            >Apple 芯片</a
          >
          <a
            class="mw-dl-btn is-ghost"
            :href="macX64"
            target="_blank"
            rel="noreferrer"
            >Intel</a
          >
        </div>
      </article>

      <article class="mw-dl-card">
        <a
          class="mw-dl-cardlink"
          :href="withBase('/guide/web-docker.html')"
          :aria-label="'NAS / 服务器 安装指南'"
          tabindex="-1"
        ></a>
        <h3><span class="mw-dl-num is-none" aria-hidden="true"></span>NAS / 服务器</h3>
        <p class="mw-dl-file">docker compose up -d</p>
        <p class="mw-dl-meta">拉镜像，浏览器打开</p>
        <div class="mw-dl-actions">
          <a class="mw-dl-btn is-ghost" :href="withBase('/guide/web-docker.html')"
            >Docker 部署</a
          >
        </div>
      </article>

      </div>

    <p v-if="failed" class="mw-dl-fallback">
      实时清单拉取失败（网络或代理限制），版本与直链以
      <a href="https://github.com/upchr/meow/releases/latest" target="_blank" rel="noreferrer"
        >Releases 页</a
      >
      为准。
    </p>
  </section>
</template>

<style scoped>
/* 外层只做底衬、不再加边框：里面每张卡本身有 1px 边框，
   再套一层框就是三层线，观感发脏（2026-12-02 截图复现）。 */
.mw-dl {
  margin: 24px 0 8px;
  padding: 20px;
  border-radius: 16px;
  background: var(--mw-panel-flat);
}

.mw-dl-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 14px;
  padding-bottom: 14px;
  border-bottom: 1px solid var(--mw-line);
}

/* 防呆提示：只列主程序、插件应用内装（见模板注释） */
.mw-dl-hint {
  margin: 0 0 14px;
  padding: 10px 12px;
  border-radius: 10px;
  border: 1px solid var(--mw-line);
  background: var(--mw-card, transparent);
  color: var(--mw-text-2, var(--mw-text));
  font-size: 13px;
  line-height: 1.6;
}

.mw-dl-hint strong {
  color: var(--mw-text);
}

.mw-dl-title {
  display: flex;
  align-items: baseline;
  gap: 12px;
  flex-wrap: wrap;
}

.mw-dl-ver {
  padding: 2px 10px;
  border: 1px solid var(--mw-cyan);
  border-radius: 999px;
  color: var(--mw-cyan);
  font-size: 12.5px;
  font-weight: 700;
}

.mw-dl-ver.is-muted {
  border-color: var(--mw-line-strong);
  color: var(--mw-text-2);
}

.mw-dl-date {
  color: var(--mw-text-2);
  font-size: 12px;
}

.mw-dl-releases {
  flex: none;
  color: var(--mw-text-2);
  font-size: 12.5px;
  text-decoration: none;
}

.mw-dl-releases:hover {
  color: var(--mw-cyan);
}

/* 三列 = 两张整齐的行；五列会把文件名折成锯齿、标题换行、第六张卡落单。 */
.mw-dl-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  /* 1fr = 两行卡片等高；否则「三行文本的卡」那一行整体更高，边界不齐。 */
  grid-auto-rows: 1fr;
  gap: 12px;
}

/* 行模板固定四段（标题 / 文件名 / 说明 / 按钮）：
   说明行吃剩余高度，六张卡的按钮落在同一条线上。
   position 是给整卡点击层（.mw-dl-cardlink）用的锚点。 */
.mw-dl-card {
  position: relative;
  display: grid;
  grid-template-rows: auto auto 1fr auto;
  padding: 14px;
  border: 1px solid var(--mw-line);
  border-radius: 12px;
  background: var(--mw-panel);
  /* 整张卡都是链接（.mw-dl-cardlink），指针要给可点反馈。 */
  cursor: pointer;
  transition: border-color 0.18s ease, background 0.18s ease;
}

.mw-dl-card:hover {
  border-color: var(--mw-line-strong);
}

.mw-dl-card:hover h3 {
  color: var(--mw-cyan);
}

.mw-dl-cardlink {
  position: absolute;
  inset: 0;
  z-index: 1;
  border-radius: inherit;
}

.mw-dl-actions {
  position: relative;
  z-index: 2;
}

.mw-dl-card h3 {
  display: flex;
  align-items: baseline;
  gap: 7px;
  margin: 0;
  padding: 0;
  border: 0;
  color: var(--mw-text);
  font-size: 14.5px;
  font-weight: 700;
  line-height: 1.4;
}

/* 序号与 Release 资产名 MeowTV_01..05 同一套，卡片顺序 = 资产顺序。 */
.mw-dl-num {
  flex: none;
  color: var(--mw-cyan);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.04em;
  opacity: 0.85;
}

/* 第 6 张不属 01~05：留一个等宽空槽让标题与上面五张左对齐，不写占位符。 */
.mw-dl-num.is-none {
  min-width: 1.55em;
}

.mw-dl-file {
  /* 固定两行高度：等宽名在 688px 文档宽度下必然折行，行数不同会把按钮推歪。
     z-index 抬高是因为文件名可能被复制，需要压在整卡点击层之上。 */
  position: relative;
  z-index: 2;
  min-height: 3.2em;
  margin: 6px 0 0;
  color: var(--mw-text-2);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.mw-dl-meta {
  /* 实测：中文行盒 22px（不是 12×1.5=18），两行 = 44px；按实测值锁死，
     否则「23.9 MB」这种一行的卡矮 8px，同排按钮就错位。 */
  min-height: 44px;
  margin: 0 0 12px;
  color: var(--mw-text-3);
  font-size: 12px;
  line-height: 1.5;
}

.mw-dl-actions {
  display: flex;
  gap: 6px;
}

.mw-dl-actions .mw-dl-btn {
  flex: 1;
}

/* 默认（浅色）用亮青实心 + 深色字：白底上的 #00897b 描边按钮对比度只有 2.4~3.0，
   不满足 AA；实心亮青底 + #04120f 字是站点 hero 主按钮同一套，对比度 > 10:1。 */
.mw-dl-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  min-height: 34px;
  padding: 6px 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: linear-gradient(135deg, #7ef8ea, #03dac5 48%, #00b9a8);
  color: #04120f;
  font-size: 12.5px;
  font-weight: 700;
  line-height: 1.25;
  text-align: center;
  text-decoration: none;
  transition: filter 0.2s ease, border-color 0.2s ease, background 0.2s ease;
}

.mw-dl-btn:hover {
  filter: brightness(1.07);
}

.mw-dl-btn.is-ghost {
  border-color: var(--mw-line-strong);
  background: transparent;
  color: var(--mw-text);
}

.mw-dl-btn.is-ghost:hover {
  border-color: var(--mw-cyan);
  color: var(--mw-text);
  filter: none;
}

/* 深色主题恢复原来的柔和描边风格（深底上 #03dac5 字对比度已经够） */
html.dark .mw-dl-btn {
  border-color: rgba(3, 218, 197, 0.72);
  background: rgba(3, 218, 197, 0.2);
  color: var(--mw-cyan);
  font-weight: 650;
}

html.dark .mw-dl-btn:hover {
  border-color: var(--mw-cyan);
  background: rgba(3, 218, 197, 0.2);
  filter: none;
}

html.dark .mw-dl-btn.is-ghost {
  border-color: var(--mw-line-strong);
  background: transparent;
  color: var(--mw-text-2);
  font-weight: 650;
}

html.dark .mw-dl-btn.is-ghost:hover {
  color: var(--mw-text);
  border-color: var(--mw-cyan);
  background: transparent;
}

.mw-dl-fallback {
  margin: 14px 0 0;
  color: var(--mw-text-3);
  font-size: 12px;
}

.mw-dl-fallback a {
  color: var(--mw-text-2);
}

@media (max-width: 1000px) {
  .mw-dl-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}

@media (max-width: 640px) {
  .mw-dl {
    padding: 14px;
  }

  .mw-dl-grid {
    grid-template-columns: minmax(0, 1fr);
  }
}
</style>

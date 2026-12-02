<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { withBase } from 'vitepress'

/**
 * 下载页顶部的「最新版本 + 一键下载」。
 *
 * 数据来自 updates 分支的 packages.json（客户端「检查更新」读的同一份清单，
 * raw.githubusercontent.com 允许跨域）。拉取失败时不阻塞阅读，回退成 Releases 链接。
 * 不写死任何版本号——版本由清单决定，和实际发布保持一致。
 */
type Pkg = {
  display_name?: string
  version?: string
  size?: number
  sha256?: string
  url?: string
}

const MANIFEST =
  'https://raw.githubusercontent.com/upchr/meow/updates/packages.json'

const packages = ref<Record<string, Pkg> | null>(null)
const generatedAt = ref('')
const failed = ref(false)

const pc = computed(() => packages.value?.['meow-pc'])
const tv = computed(() => packages.value?.['meow-tv'])
const appVersion = computed(() => pc.value?.version || tv.value?.version || '')

function fmtSize(n?: number) {
  if (!n) return ''
  return n > 1024 * 1024
    ? `${(n / 1024 / 1024).toFixed(1)} MB`
    : `${Math.round(n / 1024)} KB`
}

const RELEASES = 'https://github.com/upchr/meow/releases/latest'

/**
 * 版本化直链：Release 资产名里带版本号，所以文件名必须用清单给的版本拼。
 * 清单拉不到（断网 / 代理限制）时退回 Releases 页——标题栏已有同一个入口，
 * 卡内不再单独放「去 Releases」按钮，避免六张卡都长一样。
 */
function assetUrl(file: (v: string) => string, fromManifest?: string) {
  if (fromManifest) return fromManifest
  const v = appVersion.value
  if (!v) return RELEASES
  return `${RELEASES}/download/${file(v)}`
}

/** macOS dmg 直链：用清单里的版本号拼版本化文件名（Release 里就是这个名）。 */
function macDmg(arch: 'arm64' | 'x64') {
  return assetUrl((v) => `MeowTV_05_macos_${arch}_${v}.dmg`)
}

// 每张卡都给真实直链：飞牛按架构拆两个，TV/PC 优先用清单里的 url，
// 拿不到清单就按版本号拼——卡内不再放「去 Releases」。
const fnosX86 = computed(() => assetUrl((v) => `MeowTV_01_fnos_x86_${v}.fpk`))
const fnosArm = computed(() => assetUrl((v) => `MeowTV_01_fnos_arm_${v}.fpk`))
const tvUrl = computed(() => assetUrl((v) => `MeowTV_02_tv_${v}.apk`, tv.value?.url))
const winUrl = computed(() => assetUrl((v) => `MeowTV_04_win_setup_${v}.exe`, pc.value?.url))

onMounted(async () => {
  try {
    const res = await fetch(MANIFEST, { cache: 'no-store' })
    if (!res.ok) throw new Error(String(res.status))
    const data = await res.json()
    packages.value = data.packages || null
    generatedAt.value = (data.generated_at || '').slice(0, 10)
  } catch {
    failed.value = true
  }
})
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
        <p class="mw-dl-file">MeowTV_04_win_setup_{{ appVersion || '<版本>' }}.exe</p>
        <p class="mw-dl-meta">{{ fmtSize(pc?.size) || '安装版 · NSIS' }}</p>
        <div class="mw-dl-actions">
          <a class="mw-dl-btn" :href="winUrl" target="_blank" rel="noreferrer"
            >下载安装包</a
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
            :href="macDmg('arm64')"
            target="_blank"
            rel="noreferrer"
            >Apple 芯片</a
          >
          <a
            class="mw-dl-btn is-ghost"
            :href="macDmg('x64')"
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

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
const copied = ref('')

const pc = computed(() => packages.value?.['meow-pc'])
const tv = computed(() => packages.value?.['meow-tv'])
const appVersion = computed(() => pc.value?.version || tv.value?.version || '')

function fmtSize(n?: number) {
  if (!n) return ''
  return n > 1024 * 1024
    ? `${(n / 1024 / 1024).toFixed(1)} MB`
    : `${Math.round(n / 1024)} KB`
}

/** macOS dmg 直链：用清单里的版本号拼版本化文件名（Release 里就是这个名）。 */
function macDmg(arch: 'arm64' | 'x64') {
  const v = appVersion.value
  if (!v) return 'https://github.com/upchr/meow/releases/latest'
  return `https://github.com/upchr/meow/releases/latest/download/Meow-${v}-macos-${arch}.dmg`
}

async function copySha(name: string, sha?: string) {
  if (!sha) return
  try {
    await navigator.clipboard.writeText(sha)
    copied.value = name
    setTimeout(() => (copied.value = ''), 1600)
  } catch {
    /* 非 https / 无权限时静默，SHA 文本仍可手动选中 */
  }
}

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
        <h3>Windows</h3>
        <p class="mw-dl-file">meow-setup{{ appVersion ? `-${appVersion}` : '' }}.exe</p>
        <p class="mw-dl-meta">{{ fmtSize(pc?.size) || '安装版 · NSIS' }}</p>
        <a
          v-if="pc?.url"
          class="mw-dl-btn"
          :href="pc.url"
          target="_blank"
          rel="noreferrer"
          >下载安装包</a
        >
        <a
          v-else
          class="mw-dl-btn is-ghost"
          href="https://github.com/upchr/meow/releases/latest"
          target="_blank"
          rel="noreferrer"
          >去 Releases</a
        >
        <button
          v-if="pc?.sha256"
          class="mw-dl-sha"
          type="button"
          :title="pc.sha256"
          @click="copySha('pc', pc.sha256)"
        >
          {{ copied === 'pc' ? '已复制 SHA256' : '复制 SHA256' }}
        </button>
      </article>

      <article class="mw-dl-card">
        <h3>macOS</h3>
        <p class="mw-dl-file">
          Meow-{{ appVersion || '<版本>' }}-macos-arm64.dmg<br />
          Meow-{{ appVersion || '<版本>' }}-macos-x64.dmg
        </p>
        <p class="mw-dl-meta">Apple 芯片 / Intel 按机器选 · 未签名，右键打开</p>
        <a
          class="mw-dl-btn"
          :href="macDmg('arm64')"
          target="_blank"
          rel="noreferrer"
          >下载 Apple 芯片版</a
        >
        <a
          class="mw-dl-btn is-ghost"
          :href="macDmg('x64')"
          target="_blank"
          rel="noreferrer"
          >下载 Intel 版</a
        >
      </article>

      <article class="mw-dl-card">
        <h3>Android TV · 手机</h3>
        <p class="mw-dl-file">meow-TV{{ appVersion ? `-${appVersion}` : '' }}.apk</p>
        <p class="mw-dl-meta">{{ fmtSize(tv?.size) || 'release 签名 · Android 8.0+' }}</p>
        <a
          v-if="tv?.url"
          class="mw-dl-btn"
          :href="tv.url"
          target="_blank"
          rel="noreferrer"
          >下载 APK</a
        >
        <a
          v-else
          class="mw-dl-btn is-ghost"
          href="https://github.com/upchr/meow/releases/latest"
          target="_blank"
          rel="noreferrer"
          >去 Releases</a
        >
        <button
          v-if="tv?.sha256"
          class="mw-dl-sha"
          type="button"
          :title="tv.sha256"
          @click="copySha('tv', tv.sha256)"
        >
          {{ copied === 'tv' ? '已复制 SHA256' : '复制 SHA256' }}
        </button>
      </article>

      <article class="mw-dl-card">
        <h3>iPhone / iPad</h3>
        <p class="mw-dl-file">Meow-unsigned.ipa</p>
        <p class="mw-dl-meta">固定名，始终最新；未签名，需自签</p>
        <a
          class="mw-dl-btn"
          href="https://github.com/upchr/meow/releases/latest/download/Meow-unsigned.ipa"
          target="_blank"
          rel="noreferrer"
          >下载 IPA</a
        >
      </article>

      <article class="mw-dl-card">
        <h3>飞牛 fnOS</h3>
        <p class="mw-dl-file">
          meow_{{ appVersion || '<版本>' }}_x86.fpk<br />meow_{{ appVersion || '<版本>' }}_arm.fpk
        </p>
        <p class="mw-dl-meta">按机器架构选；也可走 FnDepot 源</p>
        <a
          class="mw-dl-btn"
          href="https://github.com/upchr/meow/releases/latest"
          target="_blank"
          rel="noreferrer"
          >去 Releases</a
        >
      </article>

      <article class="mw-dl-card">
        <h3>NAS / 服务器</h3>
        <p class="mw-dl-file">docker compose</p>
        <p class="mw-dl-meta">无需下载：拉镜像、浏览器打开</p>
        <a class="mw-dl-btn is-ghost" :href="withBase('/guide/web-docker.html')"
          >Docker 部署</a
        >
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
.mw-dl {
  margin: 24px 0 8px;
  padding: 20px;
  border: 1px solid var(--mw-line);
  border-radius: 16px;
  background: var(--mw-panel-flat);
}

.mw-dl-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 16px;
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

.mw-dl-grid {
  display: grid;
  grid-template-columns: repeat(5, minmax(0, 1fr));
  gap: 10px;
}

.mw-dl-card {
  display: flex;
  flex-direction: column;
  padding: 12px;
  border: 1px solid var(--mw-line);
  border-radius: 12px;
  background: var(--mw-panel);
}

.mw-dl-card h3 {
  margin: 0;
  padding: 0;
  border: 0;
  color: var(--mw-text);
  font-size: 13.5px;
  font-weight: 700;
}

.mw-dl-file {
  margin: 6px 0 0;
  color: var(--mw-text-2);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.mw-dl-meta {
  margin: 4px 0 10px;
  color: var(--mw-text-2);
  font-size: 11.5px;
  line-height: 1.5;
}

/* 默认（浅色）用亮青实心 + 深色字：白底上的 #00897b 描边按钮对比度只有 2.4~3.0，
   不满足 AA；实心亮青底 + #04120f 字是站点 hero 主按钮同一套，对比度 > 10:1。 */
.mw-dl-btn {
  display: block;
  margin-top: auto;
  padding: 7px 10px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: linear-gradient(135deg, #7ef8ea, #03dac5 48%, #00b9a8);
  color: #04120f;
  font-size: 12px;
  font-weight: 700;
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
  border-color: rgba(3, 218, 197, 0.5);
  background: rgba(3, 218, 197, 0.12);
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

.mw-dl-sha {
  margin-top: 8px;
  padding: 0;
  border: 0;
  background: none;
  color: var(--mw-text-2);
  font-size: 11px;
  text-align: left;
  cursor: pointer;
}

.mw-dl-sha:hover {
  color: var(--mw-cyan);
}

.mw-dl-fallback {
  margin: 14px 0 0;
  color: var(--mw-text-3);
  font-size: 12px;
}

.mw-dl-fallback a {
  color: var(--mw-text-2);
}

@media (max-width: 1100px) {
  .mw-dl-grid {
    grid-template-columns: repeat(3, minmax(0, 1fr));
  }
}

@media (max-width: 720px) {
  .mw-dl {
    padding: 14px;
  }

  .mw-dl-grid {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>

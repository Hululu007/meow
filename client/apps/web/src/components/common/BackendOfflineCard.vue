<script setup lang="ts">
import { computed } from 'vue'
import { isDesktopShell, isIosShell, currentShell, iosShellInfo } from '@/compat/shell'
import { useAppStore } from '@/stores/app'
import { backendErrorText, backendErrorTitle, backendProfileLine } from '@/utils/backendError'

/**
 * 后端离线主卡：**首页唯一**的错误出口。
 *
 * <p>三块错误面（网络横幅 / 本卡 / HomeView 自己的 EmptyState）互不感知，
 * 是 2026-11-30 截图里「一个页面三张贴纸」的根因。现在：
 *   · 首页离线只渲染本卡；
 *   · 横幅只在没有本卡的页面出现；
 *   · HomeView 在 `!store.online` 时不再渲染自己的错误。
 */
const props = defineProps<{
  /** PC 插件是否已安装（决定给"安装"还是"打开插件"） */
  pluginInstalled?: boolean
}>()

const emit = defineEmits<{
  (e: 'action', action: OfflineAction): void
}>()

type OfflineAction =
  | 'retry'
  | 'enable'
  | 'start-gateway'
  | 'bootstrap'
  | 'install'
  | 'plugin'
  | 'settings-conn'
  | 'settings-localexec'
  | 'settings-maint'
  | 'reload'
  | 'restore-embedded'

const store = useAppStore()
const shell = currentShell()
const desktop = isDesktopShell()
const ios = isIosShell()
const iosInfo = iosShellInfo() as { apiBackend?: string; apiBase?: string; setApiBackend?: unknown }

const iosOverrideActive = computed(() => {
  if (!ios) return false
  const b = String(iosInfo.apiBackend || iosInfo.apiBase || '')
  return !!b && !/^https?:\/\/127\.0\.0\.1:9978\/?$/i.test(b)
})

const title = computed(() =>
  backendErrorTitle({ provider: store.provider, shell, mode: store.mode }),
)

const reason = computed(
  () =>
    store.error ||
    backendErrorText({
      provider: store.provider,
      shell,
      base: store.backendBase,
      mode: store.mode,
      detail: store.detail,
      nativeMessage: store.nativeMessage,
      pluginInstalled: props.pluginInstalled ?? store.pluginInstalled,
    }),
)

const profileLine = computed(() =>
  backendProfileLine(
    {
      provider: store.provider,
      shell,
      base: store.backendBase,
      mode: store.mode,
      nativeMessage: store.nativeMessage,
      pluginInstalled: props.pluginInstalled ?? store.pluginInstalled,
    },
    store.gatewayRunning,
  ),
)

const primary = computed<{ action: OfflineAction; label: string }>(() => {
  if (store.provider === 'desktop-plugin') {
    const installed = props.pluginInstalled ?? store.pluginInstalled
    return installed
      ? { action: 'plugin', label: '打开本机插件' }
      : { action: 'install', label: '去安装影视后端' }
  }
  if (store.provider === 'tv-local') {
    if (store.mode === 'paused') return { action: 'enable', label: '启用本机执行' }
    if (store.gatewayRunning === false) return { action: 'start-gateway', label: '启动本机网关' }
    return { action: 'retry', label: '重试' }
  }
  if (store.provider === 'none') {
    return shell === 'ios'
      ? { action: 'retry', label: '重试' }
      : { action: 'bootstrap', label: '启动本机执行' }
  }
  return { action: 'retry', label: '重试' }
})

const secondary = computed<{ action: OfflineAction; label: string } | null>(() => {
  if (store.provider === 'same-origin') return { action: 'reload', label: '刷新页面' }
  if (store.provider === 'none') {
    // iOS 端内没地址 = 运行时没起来；老壳地址只读，给日志才有用
    if (shell === 'ios') return { action: 'settings-maint', label: '查看日志' }
    return { action: 'settings-conn', label: '手动填写地址' }
  }
  if (store.provider === 'tv-local') {
    return { action: 'settings-localexec', label: '本机执行设置' }
  }
  if (store.provider === 'ios-embedded') return { action: 'settings-maint', label: '查看日志' }
  if (store.provider === 'remote') {
    if (ios && iosOverrideActive.value) {
      return { action: 'restore-embedded', label: '恢复端内后端' }
    }
    return { action: 'settings-conn', label: '连接设置' }
  }
  return null
})

const showInstallHint = computed(() => desktop && store.provider === 'desktop-plugin' && !(props.pluginInstalled ?? store.pluginInstalled))
</script>

<template>
  <!--
    TV 协议：data-tv-scope 让返回键先关/让位；主按钮 data-tv-first 保证遥控器
    首焦点落在「能修问题」的按钮上，而不是次要按钮。
  -->
  <div
    class="mx-auto mt-10 w-full max-w-xl rounded-panel border border-hot/30 bg-card-sunken px-6 py-6 text-center"
    data-tv-scope
  >
    <div class="mx-auto grid h-10 w-10 place-items-center rounded-full bg-hot/15 text-hot">
      <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" class="h-5 w-5">
        <path d="M12 8v5" stroke-linecap="round" />
        <circle cx="12" cy="16.5" r="0.6" fill="currentColor" stroke="none" />
        <path d="M10.3 3.9 2.6 17.1A2 2 0 0 0 4.3 20h15.4a2 2 0 0 0 1.7-2.9L13.7 3.9a2 2 0 0 0-3.4 0Z" />
      </svg>
    </div>

    <div class="mt-3 text-[length:var(--fs-lg)] font-semibold text-hot">{{ title }}</div>
    <p class="mt-2 text-sm leading-relaxed text-ink-2">{{ reason }}</p>
    <p v-if="profileLine" class="mt-2 break-all font-mono text-[11px] text-ink-3">
      {{ profileLine }}
    </p>
    <p v-if="store.gatewayRetryCount > 0" class="mt-1 text-[11px] text-ink-3">
      本机网关自动恢复第 {{ store.gatewayRetryCount }} 次
    </p>

    <p v-if="showInstallHint" class="mt-3 text-xs leading-relaxed text-ink-3">
      应用本身不含后端。步骤：设置页 → 配插件源 → 点「下载」；装完会自动启动，不用重启应用。
    </p>

    <div class="mt-5 flex flex-wrap items-center justify-center gap-2.5">
      <button
        type="button"
        data-tv-first
        class="rounded-md bg-accent px-4 py-2 text-sm font-medium text-on-accent transition hover:bg-accent-dim"
        @click="emit('action', primary.action)"
      >
        {{ primary.label }}
      </button>
      <button
        v-if="secondary"
        type="button"
        class="rounded-md bg-card px-4 py-2 text-sm transition hover:bg-card-hover"
        @click="emit('action', secondary.action)"
      >
        {{ secondary.label }}
      </button>
    </div>
  </div>
</template>

/**
 * 后端「形态」判定：决定离线时**谁能修、该给什么按钮**。
 *
 * 为什么不能只用一个 `online` 布尔：同一个「连不上」在六种环境里含义完全不同 ——
 * Docker 同源要等容器重启、PC 插件要用户去插件页、TV 本机网关要原生拉活、
 * iOS 端内后端只能等 JVM、远端地址只能改地址。文案和动作必须按形态分。
 *
 * 判定顺序：先看壳身份，再看地址来源；`fpk` 是异步探测出来的（`probeCapability`），
 * 调用方要等它落定后再取 profile，否则冷启动前几秒会按 `web` 处理。
 */

import { currentShell, iosShellInfo } from '@/compat/shell'
import { apiBase, pluginBase, readManualApi } from '@/api'
import { isLoopbackUrl } from './loopback'

/** 后端形态（不是壳身份；同一壳可以有多种形态） */
export type BackendProvider =
  | 'same-origin' // 浏览器 / Docker / fnOS App / fpk：base 为空，和页面同源
  | 'remote' // 任意壳显式填了地址（NAS / Tailscale / 反代）
  | 'desktop-plugin' // Tauri 的本机插件托管
  | 'tv-local' // TV 端内网关（127.0.0.1:9978）
  | 'ios-embedded' // iOS 进程内 JVM（127.0.0.1:9978）
  | 'none' // TV / iOS 没拿到任何可用地址

export type TvBackendMode = 'local' | 'remote' | 'paused' | ''

export interface BackendProfile {
  provider: BackendProvider
  /** 生效地址；同源为空串，TV 本机网关可能是空串（用 defaultBase 兜底） */
  base: string
  /** TV 原生记录的形态；其他壳为 ''。paused 只在本机网关下有意义 */
  mode: TvBackendMode
}

export interface BackendProfileInput {
  shell: string
  base: string
  pluginBase?: string
  manual?: string
  /** iOS 桥注入的地址（resolveBase 在桥为空时会继续兜底，不能拿它判 none） */
  iosBase?: string
  tvMode?: TvBackendMode
}

/** TV 本机网关的固定端口（与 GatewayServer.PORT 一致） */
export const TV_GATEWAY_PORT = 9978
export const TV_GATEWAY_BASE = `http://127.0.0.1:${TV_GATEWAY_PORT}`

/**
 * 是不是「TV 本机网关」地址。
 *
 * 只看 loopback 不够：用户可能在 TV 上手填 `http://127.0.0.1:30011`（另一个本机服务），
 * 把它当本机网关会去调原生启动一个根本没在用的端口。端口必须是 9978。
 */
export function isTvLocalGatewayUrl(url: string): boolean {
  const raw = (url || '').trim()
  if (!raw || !isLoopbackUrl(raw)) return false
  try {
    const u = new URL(/^https?:\/\//i.test(raw) ? raw : `http://${raw}`)
    return u.port === String(TV_GATEWAY_PORT)
  } catch {
    return false
  }
}

/** iOS 端内后端（进程内 JVM）固定地址 */
export function isIosEmbeddedBase(url: string): boolean {
  return isTvLocalGatewayUrl(url)
}

/**
 * 纯函数：按壳 + 地址来源算 provider。
 *
 * 单测直接喂这个函数，不在测试里模拟 window/localStorage。
 */
export function resolveBackendProvider(i: BackendProfileInput): BackendProvider {
  const shell = (i.shell || 'web').toLowerCase()
  const base = (i.base || '').trim()
  const plugin = (i.pluginBase || '').trim()
  const manual = (i.manual || '').trim()

  if (shell === 'tv') {
    // paused 也要保持 tv-local：卡片要显示「已停用 + 启用」，不能当成没配置
    if (i.tvMode === 'paused' || i.tvMode === 'local') return 'tv-local'
    if (base && isTvLocalGatewayUrl(base)) return 'tv-local'
    return base ? 'remote' : 'none'
  }

  if (shell === 'ios') {
    const iosBase = (i.iosBase || '').trim()
    if (!iosBase) return 'none'
    return isIosEmbeddedBase(iosBase) ? 'ios-embedded' : 'remote'
  }

  if (shell === 'tauri') {
    /*
     * 与 resolveBase 的优先级一致：手填地址优先，但「回环手填 + 插件端口顺延」
     * 时插件地址更权威（9979 被占会顺延 9980/9981）。不能让 provider 判成远端
     * 而实际请求打到插件端口。
     */
    if (manual) {
      if (!(isLoopbackUrl(manual) && plugin && manual !== plugin)) return 'remote'
    }
    return 'desktop-plugin'
  }

  // web / fpk / fnOS App WebView
  return base ? 'remote' : 'same-origin'
}

/** 从运行态取一次 profile（组件/调度器用；纯判定逻辑在 resolveBackendProvider） */
export function currentBackendProfile(tvMode: TvBackendMode = ''): BackendProfile {
  const shell = currentShell()
  const base = apiBase()
  const iosBase = shell === 'ios' ? String(iosShellInfo()?.apiBase || '') : ''
  const provider = resolveBackendProvider({
    shell,
    base,
    pluginBase: pluginBase(),
    manual: readManualApi(),
    iosBase,
    tvMode,
  })
  // TV 本机网关的地址可能被用户清掉（paused/未启动），展示时用固定端口兜底；
  // `none` 不沿用 resolveBase 的 Web 兜底（同源 prefix），否则会显示一个并不存在的地址
  const effectiveBase =
    provider === 'none'
      ? ''
      : provider === 'tv-local' && !base
        ? TV_GATEWAY_BASE
        : provider === 'ios-embedded' && !base
          ? TV_GATEWAY_BASE
          : base
  return { provider, base: effectiveBase, mode: shell === 'tv' ? tvMode : '' }
}

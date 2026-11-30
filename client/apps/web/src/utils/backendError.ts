/**
 * 后端离线文案：按「形态 × 壳」生成，**不把 fetch 原文直接给用户**。
 *
 * 约束（来自真实报障）：
 *   · `Failed to fetch` / `Load failed` 对用户没有信息量，只说明"没连上"；
 *   · 同源（Docker / fpk / fnOS App）不该让用户"去设置页填写后端地址"——
 *     它们没有可填的地址，只能等服务重启；
 *   · iOS 端内后端地址由壳决定（老壳只读），也不能引导填地址；
 *   · TV 本机网关要区分「未启动 / 已停用 / 运行中但没响应」，三者动作不同。
 */

import type { BackendProvider, TvBackendMode } from './backendProfile'

export interface BackendErrorInput {
  provider: BackendProvider
  /** 壳身份：web / tauri / tv / ios / fpk */
  shell: string
  base: string
  mode?: TvBackendMode
  /** 原始错误，只作为诊断附注，不整段透传 */
  detail?: string
  /** TV 原生 bootstrap/ensure 给的 message（端口占用、jar 落地失败等） */
  nativeMessage?: string
  /** 桌面插件是否已安装；false 时文案改成安装引导 */
  pluginInstalled?: boolean
}

/** 给用户看的后端错误文案（`store.error` 的唯一来源） */
export function backendErrorText(i: BackendErrorInput): string {
  const base = (i.base || '').trim()
  const shell = (i.shell || 'web').toLowerCase()

  switch (i.provider) {
    case 'same-origin':
      if (shell === 'fpk') {
        return '猫窝服务正在启动或重启（meowd 会自动拉起后端），通常几秒内恢复。'
      }
      return `猫窝服务未就绪（同源 ${base || '/api'}）。Docker / fnOS 部署请确认后端容器或猫窝服务已启动，稍后会自动重试。`

    case 'desktop-plugin':
      if (i.pluginInstalled === false) {
        return '应用本身不含后端，需要先安装「影视后端」插件（约 37MB）。到「设置 → 本机插件」下载安装，装完会自动启动。'
      }
      return '影视后端未就绪：插件没安装、已被停止，或还没启动完成。到「设置 → 本机插件」启动它，或在「连接」里填一个可访问的后端地址。'

    case 'tv-local': {
      if (i.mode === 'paused') {
        const why = (i.nativeMessage || '').trim()
        const extra = why && !why.includes('已停用') ? `（${why.slice(0, 80)}）` : ''
        return `本机网关已停用${extra}。点「启用本机执行」即可恢复。`
      }
      const why = (i.nativeMessage || '').trim()
      const extra = why && /失败|不可用|被占|超时/.test(why) ? `（${why.slice(0, 80)}）` : ''
      const busy = i.detail === 'timeout' ? '（后端繁忙：可能有慢源占满请求队列）' : ''
      return `本机网关（${base || 'http://127.0.0.1:9978'}）暂时没有响应${extra}${busy}，正在自动重试…`
    }

    case 'ios-embedded':
      return '端内后端尚未就绪（端内 JVM 启动中）。稍等几秒会自动重试。'

    case 'none':
      if (shell === 'ios') {
        return '端内运行时不可用：端内后端没有给出地址。请重启应用；仍失败请到「设置 → 维护」查看日志。'
      }
      if (i.nativeMessage) return `本机网关未启动（${i.nativeMessage}）。`
      return '本机网关未启动。点「启用本机执行」开始，或在「连接」里填写一个可访问的后端地址。'

    case 'remote':
    default: {
      /*
       * 桌面端的三种历史文案保留（用户已经熟悉，且有测试锁着关键短语）：
       * 插件没装 / 回环地址没响应 / 远端不可达。
       */
      if (shell === 'tauri' && !base) {
        return '影视后端未就绪：插件没安装、已被停止，或还没启动完成。到「设置 → 本机插件」启动它，或在「连接」里填一个可访问的后端地址。'
      }
      if (shell === 'tauri' && /^(127\.0\.0\.1|localhost|\[::1\])/i.test(base)) {
        return `本机后端（${base}）暂时没有响应。若刚启动应用请稍等几秒；仍失败请到「设置 → 本机插件」查看后端状态。`
      }
      return `后端（${base || '同源 /api'}）暂时无法连接。请检查地址、网络或服务状态；也可到设置页更换后端地址。`
    }
  }
}

/** 卡片标题：短、能一眼看出该找谁 */
export function backendErrorTitle(i: Pick<BackendErrorInput, 'provider' | 'shell' | 'mode'>): string {
  switch (i.provider) {
    case 'same-origin':
      return '服务未就绪'
    case 'desktop-plugin':
      return '本机后端未启动'
    case 'tv-local':
      return i.mode === 'paused' ? '本机网关已停用' : '本机网关未连接'
    case 'ios-embedded':
      return '端内后端未就绪'
    case 'none':
      return i.shell === 'ios' ? '端内运行时不可用' : '本机网关未启动'
    case 'remote':
    default:
      return '连不上后端'
  }
}

/** 错误卡 / 设置页诊断行：地址 + 形态 + 网关状态 */
export function backendProfileLine(i: BackendErrorInput, gatewayRunning?: boolean | null): string {
  const base = i.base || (i.provider === 'same-origin' ? '同源 /api' : '')
  const parts: string[] = []
  if (base) parts.push(base)
  switch (i.provider) {
    case 'same-origin':
      parts.push(i.shell === 'fpk' ? 'meowd 托管' : '同源服务')
      break
    case 'remote':
      parts.push('远端后端')
      break
    case 'desktop-plugin':
      parts.push('本机插件')
      break
    case 'tv-local':
      parts.push('本机网关')
      if (i.mode === 'paused') parts.push('已停用')
      else if (gatewayRunning === false) parts.push('未运行')
      else if (gatewayRunning === true) parts.push('运行中')
      break
    case 'ios-embedded':
      parts.push('端内 JVM')
      break
    case 'none':
      parts.push(i.shell === 'ios' ? '端内运行时' : '本机网关')
      break
  }
  return parts.join(' · ')
}

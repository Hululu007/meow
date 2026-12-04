/**
 * 缓冲策略的纯判断（2026-12-05）。
 *
 * <p>抽出来的原因和 playbackPolicy 一样：这些阈值只能靠"慢源 + 真机"才验证得出，
 * 放在组件里既没法单测、也会被后续改动悄悄改坏。这里只做纯函数，
 * 副作用（改 hls.config、改 currentTime）全部留在 VideoPlayer。
 *
 * <p>设计口径（用户 2026-12-05）：
 *   · 慢源要"多缓冲、降门槛"，不能一卡就换线；
 *   · 缓冲上限由**内存预算**封顶，防低端机暴毙；
 *   · 判死看"还有没有字节在涨"，不看 currentTime 单点；
 *   · 换线是最后一级，不是第一反应。
 */

/** 用户可选的三档缓冲策略（设置页） */
export type BufferMode = 'auto' | 'low' | 'aggressive'

/** 一片的实测数据 */
export interface FragSample {
  /** 分片时长（秒） */
  durationSec: number
  /** 加载耗时（毫秒） */
  loadMs: number
}

/** 实时倍率：分片时长 / 加载耗时。>1 = 下载比播放快，缓冲在涨 */
export function fragRatio(s: FragSample): number {
  const loadSec = s.loadMs / 1000
  if (!(s.durationSec > 0) || !(loadSec > 0)) return 0
  return s.durationSec / loadSec
}

/**
 * 设备前向缓冲的字节预算（MB）。
 *
 * <p>为什么按 deviceMemory 而不是只看 tvShell：TV 盒子有 2GB 也有 8GB，
 * 一刀切 48MB 会让高配盒子白白浪费抗抖动能力，也会让 4K 源永远只有 60s。
 *
 * <p>未知内存（WKWebView 没有 deviceMemory）走保守值：TV 64MB、桌面 144MB。
 */
export function deviceBufferBudgetMB(
  deviceMemoryGB: number | undefined,
  tvShell: boolean,
  mode: BufferMode = 'auto',
): number {
  if (mode === 'low') return 48
  const mem = Number(deviceMemoryGB)
  const known = Number.isFinite(mem) && mem > 0
  let mb: number
  if (!known) mb = tvShell ? 64 : 144
  else if (mem <= 2) mb = 56
  else if (mem <= 4) mb = 88
  else if (mem <= 6) mb = 120
  else mb = 144
  // 激进档只在"桌面或 ≥6GB"上生效：低配盒子加缓冲只会换来 OOM/掉帧
  if (mode === 'aggressive' && (!tvShell || (known && mem >= 6))) mb = Math.round(mb * 1.5)
  return mb
}

export interface BufferTargetInput {
  /** 基础档：TV 60s / 桌面 90s */
  baseSec: number
  slowMode: boolean
  /** 当前档码率（bps）；未知传 0 */
  bitrateBps: number
  deviceMemoryGB?: number
  tvShell: boolean
  mode: BufferMode
}

export interface BufferTarget {
  /** hls.js 目标前向缓冲（秒） */
  targetSec: number
  /** hls.js 硬顶（秒）。等于 target，避免低码率时被 maxBufferSize 反推抬高 */
  maxSec: number
  /** 传给 hls.js 的 maxBufferSize（字节） */
  maxBufferSizeBytes: number
  /** 本次用的字节预算（MB，诊断用） */
  budgetMB: number
}

/** 慢源额外加的秒数（在基础档上加） */
export const SLOW_EXTRA_SEC = 60
/** 缓冲秒数的绝对上限：再高都是浪费内存 */
export const HARD_MAX_SEC = 300

/**
 * 动态缓冲目标。
 *
 * <p>核心是"秒数 ≤ 字节预算换出来的秒数"，所以高码率源不会因为
 * 提高 target 把内存撑爆；低码率源则能真正吃到 120s+。
 *
 * <p>base 本身超预算时（4K 60s ≈ 150MB > 88MB）仍然以 base 为准：
 * 低于 60s 的点播缓冲没有意义，这是软预算。
 */
export function adaptiveBufferTarget(i: BufferTargetInput): BufferTarget {
  const budgetMB = deviceBufferBudgetMB(i.deviceMemoryGB, i.tvShell, i.mode)
  const budgetBytes = budgetMB * 1024 * 1024
  const base = Math.max(10, Math.round(i.baseSec))
  const wanted = base + (i.slowMode ? SLOW_EXTRA_SEC : 0)
  // 码率未知时按 4Mbps 估：够保守，也不会把 1080p 源压到 30s
  const bps = i.bitrateBps > 0 ? i.bitrateBps : 4_000_000
  const secByMem = (budgetBytes * 8) / bps
  const targetSec = Math.min(HARD_MAX_SEC, Math.max(base, Math.min(wanted, Math.floor(secByMem))))
  return {
    targetSec,
    maxSec: targetSec,
    maxBufferSizeBytes: budgetBytes,
    budgetMB,
  }
}

/** 慢源检测的判定线：低于它算"生产跟不上" */
export const SLOW_RATIO = 1.15
/** 退出线：留出滞回，避免在 1.15 附近来回抖 */
export const FAST_RATIO = 1.35
/** 需要连续快多久才退出慢源模式 */
export const SLOW_EXIT_HOLD_MS = 60_000

export interface SlowEvalInput {
  active: boolean
  /** 最近 6 片，旧 → 新 */
  samples: FragSample[]
  /** 最近 180 秒内的欠载次数 */
  underruns180s: number
  /** 慢源模式下"连续快"的起点；未连续快时为 null */
  fastSinceMs: number | null
  nowMs: number
}

export interface SlowEvalResult {
  active: boolean
  fastSinceMs: number | null
  /** 触发原因，写调试面板 */
  reason: 'ratio' | 'underrun' | 'recovered' | 'hold' | 'none'
}

/**
 * 慢源模式的状态迁移（带迟滞）。
 *
 * <p>进入看最近 6 片里有多少片 < 1.15，且最近 3 片必须有慢片；
 * 一次欠载（不论比例）也直接进入 —— 一次卡顿就值得多缓冲，代价很低。
 *
 * <p>退出要连续 6 片都 > 1.35 且保持 60 秒：慢源往往是"一阵一阵"的，
 * 快两片就退出去，下一波又卡，反复进出反而更差。
 */
export function evaluateSlowMode(i: SlowEvalInput): SlowEvalResult {
  const ratios = i.samples.map(fragRatio)
  if (!i.active) {
    const last3 = ratios.slice(-3)
    const slowTotal = ratios.filter((r) => r > 0 && r < SLOW_RATIO).length
    const last3Slow = last3.some((r) => r > 0 && r < SLOW_RATIO)
    if (i.underruns180s >= 1) return { active: true, fastSinceMs: null, reason: 'underrun' }
    if (slowTotal >= 3 && last3Slow) return { active: true, fastSinceMs: null, reason: 'ratio' }
    return { active: false, fastSinceMs: null, reason: 'none' }
  }
  const allFast = ratios.length >= 6 && ratios.every((r) => r > FAST_RATIO)
  if (!allFast) return { active: true, fastSinceMs: null, reason: 'hold' }
  const since = i.fastSinceMs ?? i.nowMs
  if (i.nowMs - since >= SLOW_EXIT_HOLD_MS) {
    return { active: false, fastSinceMs: null, reason: 'recovered' }
  }
  return { active: true, fastSinceMs: since, reason: 'hold' }
}

export type StallKind = 'network' | 'decode' | 'gap' | 'hard'

export interface StallInput {
  /** 当前前向缓冲（秒） */
  aheadSec: number
  /** 距离最后一次收到字节（毫秒） */
  lastByteAgeMs: number
  /** 最近一次采样窗口内的丢帧数 */
  droppedRecent: number
  /** buffered 区间数 */
  bufferedRanges: number
  /** 播放器/HLS 记到的 HTTP 状态码，0 = 无 */
  httpCode: number
  /** 本次换源成功加载过几个分片 */
  fragsLoaded: number
}

/**
 * 卡住的四种性质，决定后续走哪条链。
 *
 * <p>顺序有讲究：
 *   1. 4xx（除 403）是硬错，换线；
 *   2. 一个分片都没成功 + 20s 没字节 = 死源，别等了；
 *   3. 缓冲见底：还有字节在涨 → 网络慢（耐等），否则死源；
 *   4. 缓冲很厚却不动 + 在丢帧 → 解码扛不住（降档/转码），换线没用；
 *   5. 多段缓冲但不连续 → 空洞，nudge。
 */
export function classifyStall(i: StallInput): StallKind {
  const code = i.httpCode || 0
  if (code >= 400 && code < 500 && code !== 403) return 'hard'
  if (i.fragsLoaded === 0 && i.lastByteAgeMs >= 20_000) return 'hard'
  if (i.aheadSec < 2) return i.lastByteAgeMs < 20_000 ? 'network' : 'hard'
  if (i.aheadSec > 8 && i.droppedRecent > 0) return 'decode'
  if (i.bufferedRanges > 1) return 'gap'
  return 'decode'
}

export type LadderAction = 'nudge' | 'downshift' | 'reload' | 'flush' | 'wait' | 'fail'

/**
 * 恢复阶梯的动作表。
 *
 * <p>0 跳洞（不破坏缓冲）、1 降档（多码率才做）、2 重拉当前片（不清缓冲）、
 * 3 清前向脏缓冲、4 继续等（有字节就等到 45s）、5 换线。
 *
 * <p>为什么把"重拉"排在"清缓冲"前：stopLoad/startLoad 不会丢已缓冲内容，
 * 代价只是一次请求；flush 会真的丢数据，能用前者就不动后者。
 */
export function ladderActionFor(step: number, hasLevels: boolean): LadderAction {
  switch (step) {
    case 0:
      return 'nudge'
    case 1:
      return hasLevels ? 'downshift' : 'reload'
    case 2:
      return 'reload'
    case 3:
      return 'flush'
    case 4:
      return 'wait'
    default:
      return 'fail'
  }
}

/** 每一级的等待预算（毫秒），到点没恢复就进下一级 */
export const LADDER_WAIT_MS = [0, 6_000, 8_000, 10_000, 20_000] as const

/** 整条阶梯的判死总时长：慢源最多耐等这么久 */
export const STALL_TOTAL_BUDGET_MS = 45_000

/**
 * 欠载恢复门槛（对标 ExoPlayer 的 bufferForPlaybackAfterRebufferMs）。
 *
 * <p>没有门槛时，一个 0.5Mbps 的源会"播 0.3 秒、卡 2 秒"地抽搐；
 * 有门槛就变成"等 5 秒、流畅播 10 秒"。只在**一次卡顿之后**生效，
 * 首次起播不拦（否则用户会以为播放器坏了）。
 */
export function rebufferGateSec(slowMode: boolean, tvShell: boolean): number {
  if (slowMode) return 5
  return tvShell ? 3 : 2
}

/** 第一次卡顿后，最多等这么久就放行，避免死等 */
export const REBUFFER_GATE_TIMEOUT_MS = 8_000

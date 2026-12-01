/**
 * 后端恢复调度器（2026-11-30）。
 *
 * <p>唯一职责：在「连不上」时按**后端形态**决定下一步，而不是所有端都无脑
 * 每 5 秒 `store.boot()`。
 *
 * <p>为什么必须分形态：同一张「后端未连接」在不同环境里修法完全不同 ——
 * Docker 只能等服务重启、PC 插件要用户去插件页、TV 本机网关可以原生拉活、
 * iOS 端内后端没有任何 JS 重启入口、远端地址只能改地址。混在一起就会出现
 * "网关没起来却提示去设置页填写地址"这种指错路。
 *
 * <p>三条硬约束：
 * 1. **静默**：周期重试只 probe，不通时不改 `phase/error`，否则离线卡片会闪；
 * 2. **不 boot-loop**：`provider === 'none'` 时只重试原生 bootstrap，绝不
 *    反复 `store.boot()`（旧实现无地址时每 5 秒闪一次，见 tv-backend-mode-restore 测试）；
 * 3. **不越权**：PC 插件不自动 start/stop；TV `paused` 不自动拉活；
 *    TV `remote` 绝不自动切回本机网关。
 */

import { onBeforeUnmount, onMounted } from 'vue'
import { listPlugins, probeBackend, refreshDesktopBase } from '@/api'
import { isDesktopShell, isIosShell, isTvShell } from '@/compat/shell'
import { logEvent } from '@/api/logs'
import { useAppStore } from '@/stores/app'
import type { BackendProfile, TvBackendMode } from '@/utils/backendProfile'
import { currentBackendProfile, TV_GATEWAY_BASE } from '@/utils/backendProfile'

/** 周期 tick（离线时 5 秒；在线时只做低频探活，省电/省流量） */
export const RECOVERY_TICK_MS = 5000
/** 在线时的探活间隔：30 秒足够发现"后端悄悄死了"，又不至于一直打远端 */
export const ONLINE_PROBE_MS = 30_000
/** 原生网关启动轮询 */
const GATEWAY_POLL_MS = 500
const GATEWAY_POLL_MAX_MS = 25_000
/** 零配置 bootstrap / 本机网关拉活的退避（ms） */
export const BOOTSTRAP_BACKOFF = [0, 3000, 8000, 20_000, 60_000]
export const ENSURE_BACKOFF = [0, 3000, 8000, 20_000]

/** TV 壳的 JSBridge 形状（旧壳方法可能缺失，全部按可选处理） */
export interface TvBridgeLike {
  connState?: () => string
  bootstrapLocal?: () => string
  bootstrapLocalFast?: () => string
  ensureLocalBackend?: () => string
  ensureLocalBackendFast?: () => string
  localGatewayRunning?: () => boolean
  startLocalGateway?: () => string
  crashLog?: () => string
}

interface TvState {
  mode: TvBackendMode
  gatewayRunning: boolean | null
  /** 原生后台启动线程还在跑（4B）；false + 失败 message = 已经失败 */
  starting: boolean
  retryCount: number
  lastError: string
  bootstrapMessage: string
  gateway: string
}

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))

export function tvBridge(): TvBridgeLike | null {
  if (typeof window === 'undefined') return null
  try {
    return (window as unknown as { meowTv?: TvBridgeLike }).meowTv || null
  } catch {
    return null
  }
}

function parseJson(raw: unknown): Record<string, any> | null {
  if (typeof raw !== 'string' || !raw.trim()) return null
  try {
    const o = JSON.parse(raw)
    return o && typeof o === 'object' ? o : null
  } catch {
    return null
  }
}

/** 读一次 TV 原生状态（失败返回 null，不抛） */
export function readTvState(bridge: TvBridgeLike | null = tvBridge()): TvState | null {
  if (!bridge || typeof bridge.connState !== 'function') return null
  try {
    const o = parseJson(bridge.connState())
    if (!o) return null
    const rawMode = String(o.mode || '')
    const mode: TvBackendMode =
      rawMode === 'local' || rawMode === 'remote' || rawMode === 'paused' ? rawMode : ''
    return {
      mode,
      gatewayRunning: typeof o.gatewayRunning === 'boolean' ? o.gatewayRunning : null,
      starting: o.starting === true,
      retryCount: Number(o.retryCount || 0) || 0,
      lastError: String(o.lastError || ''),
      bootstrapMessage: String(o.bootstrapMessage || ''),
      gateway: String(o.gateway || ''),
    }
  } catch {
    return null
  }
}

/** 退避取值：超出表尾就沿用最后一档 */
export function backoffDelay(table: number[], attempt: number): number {
  if (!table.length) return 0
  return table[Math.min(Math.max(0, attempt), table.length - 1)]
}

export interface BackendRecovery {
  /** 首屏启动：算形态 → 处理 TV 零配置 → 首次 boot */
  start(): Promise<void>
  stop(): void
  /** 手动重试（错误卡主按钮的通用分支） */
  retryNow(): Promise<void>
  /** TV 没地址时手动启动本机执行 */
  bootstrapNow(): Promise<void>
  /** TV 本机网关：手动拉活 / 启用（paused 也走这里） */
  ensureNow(force?: boolean): Promise<void>
  /** 启用本机执行（paused → active，会覆盖用户停用） */
  enableLocalNow(): Promise<void>
  /** 清空地址后由 App 调用 */
  onAddressCleared(): void
  /** 状态（错误卡展示网关重试次数等） */
  state: {
    starting: boolean
    bootstrapAttempts: number
  }
}

export function createBackendRecovery(store = useAppStore()): BackendRecovery {
  let started = false
  let tickTimer: number | undefined
  let pollTimer: number | undefined
  let graceTimer: number | undefined
  let tickBusy = false
  let lastProbeAt = 0
  /** 在线探活连续失败次数：一次超时可能只是线程池忙，别立刻判死 */
  let onlineFailStreak = 0
  let bootstrapAttempts = 0
  let nextBootstrapAt = 0
  let ensureAttempts = 0
  let nextEnsureAt = 0
  let lastTvState: TvState | null = null
  const state = { starting: false, bootstrapAttempts: 0 }

  async function refreshProfile(): Promise<BackendProfile> {
    let mode: TvBackendMode = store.mode
    let gatewayRunning: boolean | null = store.gatewayRunning
    let retryCount = store.gatewayRetryCount
    let nativeMessage = store.nativeMessage

    if (isTvShell()) {
      const tv = readTvState()
      if (tv) {
        lastTvState = tv
        mode = tv.mode || mode
        gatewayRunning = tv.gatewayRunning
        retryCount = tv.retryCount
        // 启动失败原因优先 bootstrapMessage；lastError 是 spider 的最近错误，
        // 在没有配置时容易是无关的旧值（别拿它解释"网关为什么没起来"）
        nativeMessage = tv.bootstrapMessage || tv.lastError || nativeMessage
      } else {
        // 老壳没有 connState：至少用 localGatewayRunning 判断"现在要不要 probe"
        const b = tvBridge()
        if (b && typeof b.localGatewayRunning === 'function') {
          try {
            gatewayRunning = !!b.localGatewayRunning()
          } catch {
            /* 桥异常按未知处理 */
          }
        }
      }
    }

    const profile = currentBackendProfile(mode)
    store.setBackendProfile({
      provider: profile.provider,
      base: profile.base,
      mode,
      gatewayRunning,
      gatewayRetryCount: retryCount,
      nativeMessage,
    })
    return profile
  }

  function setGatewayBase(url: string) {
    if (typeof localStorage === 'undefined') return
    try {
      localStorage.setItem('meow.api', url || TV_GATEWAY_BASE)
    } catch {
      /* 私密模式/配额满：不影响后续请求（壳会在下一次 onResume 注入） */
    }
  }

  function stopPoll() {
    if (pollTimer !== undefined) {
      window.clearInterval(pollTimer)
      pollTimer = undefined
    }
  }

  /**
   * 宽限结束后立刻复检一次。
   *
   * 没有它，宽限期内失败要等下一个 5 秒 tick，再叠加 probe 2.5 秒超时，
   * 首页要 9~10 秒才看到错误卡（web 实测）。这里按剩余宽限精确补一发。
   */
  function scheduleGraceTick() {
    if (graceTimer !== undefined || !started) return
    const wait = Math.max(50, store.graceUntil - Date.now() + 60)
    graceTimer = window.setTimeout(() => {
      graceTimer = undefined
      void tick()
    }, wait)
  }

/** 原生启动失败 message 的判据（成功/进行中不算失败） */
function isLocalStartFailure(msg: string): boolean {
  if (!msg) return false
  if (msg.includes('已就绪') || msg.includes('正在')) return false
  return /失败|不可用|被占/.test(msg)
}

/**
 * 原生异步启动后的轮询：网关端口可连 → 写地址 → boot。
 *
 * 4B 方案（用户拍板）：TV 的 `bootstrapLocal` / `ensureLocalBackend` 是同步
 * JNI，直接调用会冻结 JS。新壳提供 *Fast 版本立即返回，这里轮询 `connState`。
 */
function pollGatewayStart(): void {
  stopPoll()
  const deadline = Date.now() + GATEWAY_POLL_MAX_MS
  pollTimer = window.setInterval(async () => {
    const tv = readTvState()
    if (tv) {
      lastTvState = tv
      store.setBackendProfile({
        provider: store.provider,
        base: store.backendBase,
        mode: tv.mode || store.mode,
        gatewayRunning: tv.gatewayRunning,
        gatewayRetryCount: tv.retryCount,
        nativeMessage: tv.bootstrapMessage || tv.lastError || '',
      })
      if (tv.gatewayRunning) {
        stopPoll()
        state.starting = false
        setGatewayBase(tv.gateway || TV_GATEWAY_BASE)
        await refreshProfile()
        await store.boot({ silent: true })
        return
      }
      // 后台线程已经结束且给了失败原因：不用等满 25 秒
      if (!tv.starting && isLocalStartFailure(tv.bootstrapMessage)) {
        stopPoll()
        state.starting = false
        store.nativeMessage = tv.bootstrapMessage.slice(0, 160)
        store.markOffline()
        return
      }
    }
    if (Date.now() >= deadline) {
      stopPoll()
      state.starting = false
      store.nativeMessage = (tv?.bootstrapMessage || '本机网关启动超时').slice(0, 160)
      store.markOffline()
    }
  }, GATEWAY_POLL_MS)
}

  /** 启动/拉活本机网关：优先 4B 的 Fast 版本，旧壳只做手动（不自动 start） */
  async function startGatewayNative(kind: 'bootstrap' | 'ensure'): Promise<'started' | 'running' | 'failed' | 'blocked'> {
    const bridge = tvBridge()
    if (!bridge) return 'blocked'

    if (store.mode === 'paused') return 'blocked'

    const fast = kind === 'bootstrap' ? bridge.bootstrapLocalFast : bridge.ensureLocalBackendFast
    const sync = kind === 'bootstrap' ? bridge.bootstrapLocal : bridge.ensureLocalBackend

    // 已在运行：直接写地址（原生 onResume 也会注入，这里先让请求可用）
    if (bridge.localGatewayRunning?.()) {
      setGatewayBase(lastTvState?.gateway || TV_GATEWAY_BASE)
      await refreshProfile()
      return 'running'
    }

    if (typeof fast === 'function') {
      const o = parseJson(fast.call(bridge))
      if (!o) return 'failed'
      if (o.paused) {
        store.nativeMessage = '本机网关已停用'
        store.markOffline()
        return 'blocked'
      }
      if (o.ok) {
        state.starting = true
        store.markStarting('正在启动本机网关…')
        logEvent('info', 'gateway', `本机网关启动请求已受理（${kind}）`)
        if (o.gateway) setGatewayBase(String(o.gateway))
        pollGatewayStart()
        return o.starting || !o.running ? 'started' : 'running'
      }
      store.nativeMessage = String(o.message || '').slice(0, 160)
      logEvent('error', 'gateway', `本机网关启动失败（${kind}）：${store.nativeMessage}`)
      store.markOffline()
      return 'failed'
    }

    /*
     * 旧壳没有 Fast 版本：
     *   · bootstrap 仍走同步版（旧 APK 的页面本来也是同步调用，行为不变）；
     *   · ensure 是本次新增的"运行时拉活"，旧壳没有 paused 语义，自动调用
     *     会让"停用"在后台被悄悄撤销 —— 只允许用户手动点「启用」。
     */
    if (typeof sync === 'function' && kind === 'bootstrap') {
      const o = parseJson(sync.call(bridge))
      if (!o) return 'failed'
      if (o.paused) {
        store.nativeMessage = '本机网关已停用'
        store.markOffline()
        return 'blocked'
      }
      if (o.ok && o.gateway) {
        setGatewayBase(String(o.gateway))
        await refreshProfile()
        return 'running'
      }
      store.nativeMessage = String(o.message || '').slice(0, 160)
      store.markOffline()
      return 'failed'
    }

    return 'blocked'
  }

  async function bootstrapIfNeeded(force = false): Promise<'started' | 'running' | 'failed' | 'blocked' | 'skip'> {
    if (!isTvShell()) return 'skip'
    if (store.provider !== 'none') return 'skip'
    if (store.mode === 'paused') return 'blocked'
    if (typeof localStorage !== 'undefined' && localStorage.getItem('meow.api')) return 'skip'

    const now = Date.now()
    if (!force && now < nextBootstrapAt) return 'skip'
    const delay = backoffDelay(BOOTSTRAP_BACKOFF, bootstrapAttempts)
    bootstrapAttempts += 1
    state.bootstrapAttempts = bootstrapAttempts
    nextBootstrapAt = now + delay

    return startGatewayNative('bootstrap').catch(() => {
      // 旧壳桥可能抛（origin 校验/方法签名变）：不能让异常冒到 5 秒定时器里
      store.nativeMessage = '本机执行桥调用失败'
      store.markOffline()
      return 'failed' as const
    })
  }

  async function ensureGateway(force = false): Promise<void> {
    if (store.provider !== 'tv-local') return
    if (store.mode === 'paused') {
      store.markOffline()
      return
    }
    if (store.gatewayRunning === true) return

    const now = Date.now()
    if (!force && now < nextEnsureAt) return
    const delay = backoffDelay(ENSURE_BACKOFF, ensureAttempts)
    ensureAttempts += 1
    nextEnsureAt = now + delay

    const r = await startGatewayNative('ensure').catch(() => {
      store.nativeMessage = '本机执行桥调用失败'
      logEvent('error', 'gateway', '本机执行桥调用异常（ensure）')
      store.markOffline()
      return 'failed' as const
    })
    if (r === 'running') await store.boot({ silent: true })
  }

  async function refreshPluginInstalled() {
    if (!isDesktopShell()) return
    try {
      const list = await listPlugins()
      const backend = list.find((p) => p.required)
      store.pluginInstalled = !!backend?.installed
    } catch {
      /* 拿不到就按已安装处理，避免误导 */
    }
  }

  /** 一次完整判定：刷新形态 → 按 provider 决定动作 → 只 probe 不通就不动 UI */
  async function tick(): Promise<void> {
    if (!started || tickBusy) return
    tickBusy = true
    try {
      await refreshProfile()
      if (store.phase === 'online') {
        /*
         * 在线也要低频探活：后端/网关在运行中悄悄死掉时，页面上的旧请求失败
         * 不会写 store.error（只有 net-unhealthy 横幅），首页会一直显示旧内容。
         * 30 秒一次 `_hb`，发现断了立刻切到离线卡；恢复仍走下面的 5 秒快路径。
         */
        const now = Date.now()
        // 本机网关是回环请求，5 秒探一次很便宜；远端/同源保持 30 秒省流量
        const interval = store.provider === 'tv-local' ? RECOVERY_TICK_MS : ONLINE_PROBE_MS
        if (now - lastProbeAt < interval) return
        lastProbeAt = now
        const alive = await probeBackend()
        if (alive.ok) {
          onlineFailStreak = 0
          return
        }
        // 连两次不通才判死：TV 本机网关在搜索/转码占满线程池时，单次 `_hb`
        // 超时并不代表后端挂了（ApiServer 自己的看门狗也把 busy 与 dead 分开）
        onlineFailStreak += 1
        if (onlineFailStreak < 2) return
        onlineFailStreak = 0
        store.detail = alive.reason
        logEvent('warn', 'gateway', `在线探活连续失败，转离线（${alive.reason}）`)
        store.markOffline()
        return
      }
      // 原生启动线程还在跑：poll 会负责收尾，这里 probe 只会把界面打回离线
      if (state.starting) return
      if (Date.now() < store.graceUntil) {
        store.phase = 'starting'
        scheduleGraceTick()
        return
      }

      const provider = store.provider

      if (provider === 'none') {
        if (isTvShell()) {
          const r = await bootstrapIfNeeded(false)
          if (r === 'failed' || r === 'blocked') store.markOffline()
          // 退避等待期间也别一直挂着"启动中"：给卡片，下一轮仍会重试
          else if (r === 'skip' && Date.now() >= store.graceUntil) store.markOffline()
        } else {
          // iOS 端内地址缺失：没有 JS 重启入口，只能等用户重启/看日志
          store.markOffline()
        }
        return
      }

      if (provider === 'tv-local') {
        if (store.mode === 'paused') {
          store.markOffline()
          return
        }
        // 没有原生桥（首帧 UA 兜底/极老壳）：没得拉活，直接 probe 地址
        if (store.gatewayRunning !== true && tvBridge()) {
          await ensureGateway(false)
          return
        }
      }

      if (provider === 'desktop-plugin') {
        // 用户可能在设置页/外部把插件启停了：先刷新端口，否则一直 ping 旧地址
        await refreshDesktopBase()
        await refreshPluginInstalled()
        await refreshProfile()
        if (!store.backendBase) {
          store.markOffline()
          return
        }
      }

      const probe = await probeBackend()
      if (probe.ok) {
        onlineFailStreak = 0
        await store.boot({ silent: true })
        return
      }
      store.detail = probe.reason
      store.markOffline()
    } finally {
      tickBusy = false
    }
  }

  async function start(): Promise<void> {
    if (started) return
    started = true

    /*
     * 把上次本机网关的崩溃记录并入客户端日志（只报新内容）。
     *
     * 2026-12-01：crash.log 原来只能在设置页手动点开，AI 面板/日志页
     * 完全看不到；而 :spider 崩溃正是"网关忽然没了"的唯一现场。
     * 同一条崩溃只记一次（按文本比较），避免每次进页面重复刷。
     */
    try {
      const crash = tvBridge()?.crashLog?.()
      if (crash) {
        const key = 'meow.gw.crash.reported'
        const prev = typeof localStorage !== 'undefined' ? localStorage.getItem(key) : null
        if (crash !== prev) {
          logEvent('error', 'gateway', '上次本机网关崩溃记录：' + String(crash).slice(0, 2000))
          try {
            localStorage.setItem(key, crash)
          } catch {
            /* ignore */
          }
        }
      }
    } catch {
      /* 旧壳没有 crashLog */
    }

    /*
     * fpk 是异步探测的：不先等它，冷启动前 1–2 秒会按 web 同源文案渲染。
     * 最多等 800ms —— 探测不通时不能拖着首屏。
     */
    if (currentBackendProfile().provider === 'same-origin') {
      try {
        const { probeCapability } = await import('@/stores/appUpdate')
        /*
         * 不 await：fpk 探测要打一次 `/api/_shell/info`，等它会把 Docker/Web
         * 的首屏 boot 推迟最多 800ms（旧实现踩过）。先按同源启动，探测落定后
         * 若变成 fpk 再刷新文案/形态即可。
         */
        void probeCapability()
          .then(async () => {
            await refreshProfile()
            if (!store.online && store.phase === 'offline') store.markOffline()
          })
          .catch(() => {})
      } catch {
        /* 探测失败按 web 处理 */
      }
    }

    await refreshProfile()

    // 启动宽限：宽限内失败只显示「正在启动…」，不弹大红卡片
    if (isDesktopShell()) store.beginGrace(4000)
    else if (isIosShell()) store.beginGrace(3000)
    else store.beginGrace(3000)

    if (isDesktopShell()) {
      await refreshDesktopBase()
      await refreshPluginInstalled()
      await refreshProfile()
    }

    // TV：零配置先起网关，起了就直接等轮询 boot；不要在启动窗口里先报离线
    if (isTvShell()) {
      const r = await bootstrapIfNeeded(true)
      if (r !== 'started') {
        if (store.provider === 'tv-local' && store.gatewayRunning !== true && store.mode !== 'paused') {
          await ensureGateway(true)
          if (state.starting) {
            startTimers()
            return
          }
        }
        await store.boot()
      }
    } else {
      await store.boot()
    }

    // 宽限期内失败：精确等到宽限结束再复检，别傻等下一个 5 秒 tick
    if (!store.online && store.phase === 'starting') scheduleGraceTick()

    startTimers()
  }

  function startTimers() {
    if (tickTimer === undefined && typeof window !== 'undefined') {
      tickTimer = window.setInterval(() => void tick(), RECOVERY_TICK_MS)
    }
    if (typeof document !== 'undefined') {
      document.addEventListener('visibilitychange', onVisible)
    }
    if (typeof window !== 'undefined') {
      window.addEventListener('meow:apibase', onAddressCleared)
      // 网络进程被回收 / 网关断开：App 会派这个事件，立刻探一次，不等 30 秒
      window.addEventListener('meow:net-unhealthy', onNetUnhealthy)
    }
  }

  function onNetUnhealthy() {
    lastProbeAt = 0
    void tick()
  }

  function stop(): void {
    started = false
    if (tickTimer !== undefined) window.clearInterval(tickTimer)
    tickTimer = undefined
    if (graceTimer !== undefined) window.clearTimeout(graceTimer)
    graceTimer = undefined
    stopPoll()
    if (typeof document !== 'undefined') document.removeEventListener('visibilitychange', onVisible)
    if (typeof window !== 'undefined') {
      window.removeEventListener('meow:apibase', onAddressCleared)
      window.removeEventListener('meow:net-unhealthy', onNetUnhealthy)
    }
  }

  function onVisible() {
    if (typeof document === 'undefined' || document.visibilityState !== 'visible') return
    void (async () => {
      // 回前台：TV 端内网关可能被系统回收，先问一次原生，再走常规 tick
      if (
        isTvShell() &&
        store.provider === 'tv-local' &&
        store.mode !== 'paused' &&
        store.gatewayRunning !== true
      ) {
        await ensureGateway(true)
        // 已经在启动：让 poll 收尾，别让 tick 的 probe 把界面打回 offline
        if (state.starting) return
      }
      await tick()
    })()
  }

  function onAddressCleared() {
    void (async () => {
      await refreshProfile()
      if (isTvShell() && store.provider === 'none') {
        const r = await bootstrapIfNeeded(true)
        if (r === 'started') return
      }
      await tick()
    })()
  }

  async function retryNow(): Promise<void> {
    await refreshProfile()
    if (store.provider === 'tv-local') {
      if (store.mode === 'paused') return enableLocalNow()
      if (store.gatewayRunning !== true) return ensureNow(true)
    }
    if (store.provider === 'none') return bootstrapNow()
    await store.boot()
  }

  async function bootstrapNow(): Promise<void> {
    const r = await bootstrapIfNeeded(true)
    if (r === 'started') return
    if (r === 'running') {
      await store.boot()
      return
    }
    await tick()
  }

  async function ensureNow(force = true): Promise<void> {
    if (store.provider === 'tv-local' && store.mode === 'paused') {
      await enableLocalNow()
      return
    }
    const bridge = tvBridge()
    /*
     * 旧壳没有 Fast/ensure 桥：自动路径不许调 startLocalGateway（会让"停用"
     * 在后台被撤销），但这是**用户点了按钮**的手动动作，必须真的去起。
     */
    if (bridge && !bridge.ensureLocalBackendFast && typeof bridge.startLocalGateway === 'function') {
      await enableLocalNow()
      return
    }
    await ensureGateway(force)
    if (!state.starting) await tick()
  }

  /** 用户明确点「启用本机执行」：允许覆盖 paused（原生 startLocalGateway 会写回 local） */
  async function enableLocalNow(): Promise<void> {
    const bridge = tvBridge()
    if (!bridge || typeof bridge.startLocalGateway !== 'function') {
      store.nativeMessage = '当前壳版本不支持本机执行'
      logEvent('error', 'gateway', '手动启用失败：当前壳不支持本机执行')
      store.markOffline()
      return
    }
    store.markStarting('正在启用本机执行…')
    // 先让首帧画出来，再调同步 JNI（4B 的静态兜底）
    await sleep(30)
    try {
      const url = bridge.startLocalGateway()
      if (!url) {
        store.nativeMessage = '网关启动失败（12 秒内未就绪：端口被占用或网关进程崩溃）'
        logEvent('error', 'gateway', `手动启用失败：${store.nativeMessage}`)
        store.markOffline()
        return
      }
      logEvent('info', 'gateway', `手动启用成功：${url}`)
      setGatewayBase(url)
      await refreshProfile()
      await store.boot()
    } catch (e: any) {
      store.nativeMessage = String(e?.message || e).slice(0, 160)
      logEvent('error', 'gateway', `手动启用异常：${store.nativeMessage}`)
      store.markOffline()
    }
  }

  return {
    start,
    stop,
    retryNow,
    bootstrapNow,
    ensureNow,
    enableLocalNow,
    onAddressCleared,
    state,
  }
}

/** 组件内使用：挂载/卸载自动管理 */
export function useBackendRecovery(): BackendRecovery {
  const recovery = createBackendRecovery()
  onMounted(() => void recovery.start())
  onBeforeUnmount(() => recovery.stop())
  return recovery
}

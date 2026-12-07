import { onActivated, onMounted, onUnmounted } from 'vue'
import { onBeforeRouteLeave } from 'vue-router'

/**
 * 页面返回时恢复滚动位置与本页焦点。
 *
 * <p><b>为什么需要它</b>：TV 上从首页点海报进详情、按返回，首页会回到顶部
 * （`router` 的 `scrollBehavior` 原来一律 `{ top: 0 }`）。用户刚看的那一屏没了，
 * 得重新按十几次方向键找回原位置。收藏、历史、片库、搜索结果同理。
 *
 * <p><b>为什么不能只靠 router 的 savedPosition</b>：它只记住 window 的
 * `scrollX/Y`。而 TV 上真正滚动的经常是**页面内部的某个 div**
 * （设置页右栏、弹层内容区），window 的 scrollY 恒为 0 —— savedPosition
 * 永远是 `{top:0}`，等于没恢复。
 *
 * <p><b>做法</b>：
 * <ol>
 *   <li>卸载时记住"滚动量最大的那个容器"的 scrollTop（找不到就用 window）</li>
 *   <li>以及当前 `.meow-tv-focus` 元素的选择器路径</li>
 *   <li>重新挂载时恢复两者；焦点元素找不到就退回原来的元素</li>
 * </ol>
 *
 * <p><b>为什么不恢复焦点到"第 N 个卡片"</b>：列表可能在返回时被重新拉取
 * （首页每次进来都会 refresh），顺序可能变。用元素自身可识别的特征
 * （seen 选择器路径）更稳；找不到就只恢复滚动，至少位置对。
 */
/**
 * 目标位置在**当次渲染**里够不够滚过去。
 *
 * <p>★ 2026-12-07 用户报「点回首页偶发闪屏」：正常进首页看不出恢复动作
 * （快照缓存让内容高度首帧就够）；偶发的是「首页快照被淘汰/页面重载后
 * 缓存为空，但 sessionStorage 里还留着上次的深位置」——旧实现会在 2 秒里
 * 每 120ms 重试，数据一到就把已经显示出来的页面**突然拽到第 3/4 行**。
 * 所以恢复只做**一次**：高度不够就放弃（停在顶部），绝不追着内容增长走。
 */
export function canRestoreTo(top: number, maxScroll: number): boolean {
  if (!Number.isFinite(top) || top <= 0) return true
  return maxScroll + 8 >= top
}

export interface ReturnRestoreOptions {
  /**
   * TV 专用：只有焦点落在这个选择器内，才记录"内容焦点快照"。
   *
   * <p>★ 2026-12-07 用户报「TV 回首页不保留位置」：TV 去「设置」必须把焦点
   * 移到顶栏，而焦点移动本身会把页面滚到顶部 —— 离开时保存的 top 已经是 0，
   * 焦点还是顶部分类胶囊；返回后滚动恢复被焦点恢复的 scrollIntoView 覆盖。
   * 首页传 `.poster-card` 后，焦点在卡片上时持续记录"最后一张卡片 + 当时
   * scrollTop"，离开时若焦点已在顶栏就用这份快照，而不是当前顶部位置。
   */
  contentSelector?: string
  /** 内容快照时效（默认 5 分钟）：太久以前的位置不恢复，避免"故意回顶"被拽走 */
  contentTtlMs?: number
}

export function useReturnRestore(key: string, opts: ReturnRestoreOptions = {}): void {
  const storageKey = `meow.restore.${key}`
  const CONTENT_TTL = opts.contentTtlMs ?? 5 * 60_000
  /** 最后一次"焦点在内容区"时的滚动位置 + 焦点路径（TV 用） */
  let lastContent: { top: number; focus: string; at: number } | null = null

  function currentTop(): number {
    return (
      window.scrollY ||
      (document.scrollingElement ? document.scrollingElement.scrollTop : 0) ||
      document.documentElement.scrollTop ||
      0
    )
  }

  function onTvFocusEvent(): void {
    if (!opts.contentSelector) return
    const el = document.querySelector('.meow-tv-focus')
    if (!(el instanceof HTMLElement)) return
    if (!el.closest(opts.contentSelector)) return
    const top = currentTop()
    /*
     * ★ 只往"更深"更新（2026-12-07 真机流程修正）：
     *   用户去设置要一路按上键，焦点会依次经过上面每一行卡片；
     *   若按"最后一次内容焦点"记，快照会被最后经过的第一行覆盖，
     *   返回时又回到顶部。这里保留本次浏览到达过的最深位置；
     *   往上翻的中间态（top 明显变小）不覆盖快照。
     */
    if (lastContent && top + 8 < lastContent.top) return
    lastContent = { top, focus: focusPath(el), at: Date.now() }
  }

  /** 找当前滚动量最大的可见容器（含 window）。 */
  function activeScroller(): { el: HTMLElement | null; top: number } {
    const winTop =
      window.scrollY ||
      (document.scrollingElement ? document.scrollingElement.scrollTop : 0) ||
      document.documentElement.scrollTop ||
      0
    let best: HTMLElement | null = null
    let bestTop = winTop
    const nodes = document.querySelectorAll('main *, body > div *')
    for (let i = 0; i < nodes.length; i++) {
      const e = nodes[i] as HTMLElement
      if (!e.scrollTop) continue
      const oy = getComputedStyle(e).overflowY
      if (oy !== 'auto' && oy !== 'scroll') continue
      if (e.scrollTop > bestTop) {
        best = e
        bestTop = e.scrollTop
      }
    }
    return { el: best, top: bestTop }
  }

  /**
   * 给"当前焦点元素"生成一个稳定的路径。
   *
   * <p>优先用能唯一识别它的属性（data-* / id / href），实在没有就用
   * "父元素 nth-child 链"——后者在列表重排后会失效，所以只是兜底。
   */
  function focusPath(target?: Element | null): string {
    const el = target || document.querySelector('.meow-tv-focus')
    if (!el || !(el instanceof HTMLElement)) return ''
    const ds = el.dataset || {}
    for (const k of Object.keys(ds)) {
      if (k === 'tvScope' || k === 'tvScroll' || k === 'tvFirst') continue
      if (ds[k]) return `[data-${k.replace(/[A-Z]/g, (m) => '-' + m.toLowerCase())}="${ds[k]}"]`
    }
    if (el.id) return '#' + el.id
    const href = el.getAttribute('href')
    if (href) return `${el.tagName.toLowerCase()}[href="${href}"]`
    // 兜底：从 main 往下数 nth-child
    const parts: string[] = []
    let cur: HTMLElement | null = el
    while (cur && cur !== document.body && parts.length < 6) {
      const parent: HTMLElement | null = cur.parentElement
      if (!parent) break
      const idx = Array.prototype.indexOf.call(parent.children, cur) + 1
      parts.unshift(`${cur.tagName.toLowerCase()}:nth-child(${idx})`)
      cur = parent
    }
    return parts.join(' > ')
  }

  function save(): void {
    try {
      const s = activeScroller()
      let top = s.top
      let cls = s.el ? s.el.className : ''
      let focus = focusPath()
      /*
       * TV：离开时焦点已经不在内容区（典型是移到顶栏去点设置），
       * 当前 top 通常已被焦点滚动带成 0。此时改用最近一次"焦点在卡片上"
       * 的快照；PC 没有 meow:tv-focus，lastContent 恒为 null，行为不变。
       */
      if (opts.contentSelector && lastContent && Date.now() - lastContent.at <= CONTENT_TTL) {
        const cur = document.querySelector('.meow-tv-focus')
        const inContent = cur instanceof HTMLElement && !!cur.closest(opts.contentSelector)
        if (!inContent && lastContent.top > 0) {
          top = lastContent.top
          cls = ''
          focus = lastContent.focus
        }
      }
      const payload = {
        top,
        // 记录是哪个容器：用它的 class 前缀做标记，恢复时重新找
        cls,
        focus,
      }
      sessionStorage.setItem(storageKey, JSON.stringify(payload))
    } catch {
      /* sessionStorage 不可用（隐私模式）就不恢复，不影响主流程 */
    }
  }

  /** 正在进行的恢复；用户一操作/组件卸载就取消，避免"延迟跳位"。 */
  let cancelRestore: (() => void) | null = null

  function stopRestore(): void {
    if (cancelRestore) {
      cancelRestore()
      cancelRestore = null
    }
  }

  function restore(): void {
    stopRestore()
    let payload: { top?: number; cls?: string; focus?: string } | null = null
    try {
      const raw = sessionStorage.getItem(storageKey)
      if (!raw) return
      payload = JSON.parse(raw)
      // 用一次就清掉：下次"新导航"进来不该还停在旧位置
      sessionStorage.removeItem(storageKey)
    } catch {
      return
    }
    if (!payload) return

    const targetTop = Math.max(0, Number(payload.top) || 0)
    let stopped = false
    let timer = 0
    let tries = 0

    /*
     * 用户一旦滚轮/触摸/按键，说明他已经在操作这一屏了 —— 立即放弃恢复。
     * 旧实现没有这个出口，用户开始往下翻之后还会被 120ms 的重试拽回去。
     */
    const onUserInput = () => finish()
    function finish(): void {
      if (stopped) return
      stopped = true
      if (timer) {
        window.clearTimeout(timer)
        timer = 0
      }
      window.removeEventListener('wheel', onUserInput, true)
      window.removeEventListener('touchstart', onUserInput, true)
      window.removeEventListener('pointerdown', onUserInput, true)
      window.removeEventListener('keydown', onUserInput, true)
      cancelRestore = null
    }
    cancelRestore = finish
    window.addEventListener('wheel', onUserInput, { capture: true, passive: true })
    window.addEventListener('touchstart', onUserInput, { capture: true, passive: true })
    window.addEventListener('pointerdown', onUserInput, { capture: true, passive: true })
    window.addEventListener('keydown', onUserInput, true)

    const attempt = () => {
      if (stopped) return
      tries++
      /*
       * 滚动只认「当次已经渲染出来的高度」：
       *   够 → 恢复一次；不够 → 放弃，停在顶部。
       * 不再按 120ms 一直重试 2 秒：那正是「首页快照被淘汰时，数据一到
       * 页面突然跳到第 3/4 行」的成因（2026-12-07 用户报偶发闪屏）。
       */
      let scrollOk = true
      try {
        if (targetTop > 0) {
          if (payload!.cls) {
            // 按 class 找同一个容器（取首个匹配，足够区分"右栏/内容区"这类）
            const first = payload!.cls.split(/\s+/).filter(Boolean)[0]
            const el = first
              ? (document.querySelector('.' + CSS.escape(first)) as HTMLElement | null)
              : null
            if (!el || !canRestoreTo(targetTop, el.scrollHeight - el.clientHeight)) {
              scrollOk = false
            } else {
              el.scrollTop = targetTop
              scrollOk = Math.abs(el.scrollTop - targetTop) < 8
            }
          } else {
            const doc = document.scrollingElement || document.documentElement
            if (!canRestoreTo(targetTop, doc.scrollHeight - window.innerHeight)) {
              scrollOk = false
            } else {
              window.scrollTo(0, targetTop)
              const now =
                window.scrollY ||
                (document.scrollingElement ? document.scrollingElement.scrollTop : 0)
              scrollOk = Math.abs(now - targetTop) < 8
            }
          }
        }
      } catch {
        scrollOk = false
      }
      if (!scrollOk) {
        // 内容和上次不是同一份（快照被淘汰/换站/渲染层重载）：宁可不恢复
        finish()
        return
      }

      /*
       * ★ 焦点是否恢复成功，要单独判。
       *
       * 踩过（2026-10-30 实测「片库页添加弹框返回没聚焦到原位置」）：
       * 原来只判 window 滚动量是否到位，`top` 为 0 时首帧就 scrollDone=true，
       * 于是**立刻停止重试**——可那一刻目标按钮还没渲染出来，
       * `querySelector` 命中不到，focus 就永远没恢复。
       *
       * 焦点只给 3 次（约 360ms）机会：它依赖同一次渲染的 DOM，
       * 正常一帧内就出现；等更久说明列表已经换了，再恢复也是错位。
       */
      let focusDone = !payload!.focus
      if (payload!.focus) {
        const target = document.querySelector(payload!.focus)
        // 内容快照只允许落回内容区：列表刷新后 nth-child 可能指向顶栏，
        // 那样又会把视口拽回顶部（这次修复要解决的正是它）。
        const inContent =
          !opts.contentSelector ||
          (target instanceof HTMLElement && !!target.closest(opts.contentSelector))
        if (target && inContent && (target as HTMLElement).getBoundingClientRect().width > 2) {
          /*
           * 走 `__meowTvFocus` 而不是手动加 class。
           *
           * 手动 `classList.add('meow-tv-focus')` 只画框，**不会同步 tv-nav
           * 内部的 current 索引**；下一次按方向键时它会从旧索引（通常是 -1）
           * 出发算几何，表现为"按一下方向键，焦点从别处开始跳"。
           * `__meowTvFocus` 内部就是 `highlight()`，两件事一起做。
           */
          const w = window as unknown as {
            __meowTvFocus?: (t: Element, pin?: boolean) => boolean
          }
          if (typeof w.__meowTvFocus === 'function') {
            // pin=true：挡住 initialFocus 的两次兜底落点（否则恢复完立刻被改）
            if (w.__meowTvFocus(target, true)) focusDone = true
          } else {
            // 非 TV 环境（没有 tv-nav）：手动标一下，浏览器里也只是视觉提示
            document.querySelectorAll('.meow-tv-focus').forEach((e) => {
              e.classList.remove('meow-tv-focus')
            })
            target.classList.add('meow-tv-focus')
            focusDone = true
          }
        }
      }
      if (!focusDone && tries < 3) {
        timer = window.setTimeout(attempt, 120)
      } else {
        finish()
      }
    }
    requestAnimationFrame(() => requestAnimationFrame(attempt))
  }

  onMounted(() => {
    restore()
    window.addEventListener('pagehide', save)
    // TV 焦点快照：tv-nav 每次移焦都会广播（只加 class 不调 focus()）
    if (opts.contentSelector) window.addEventListener('meow:tv-focus', onTvFocusEvent)
  })
  /*
   * ★ 关键：必须在**离开路由之前**保存。
   *
   * 踩过（实测）：只靠 onUnmounted 保存时，那一刻路由已经切走了
   * （`route.path` 已经是新页面），而 activeScroller() 是在当前 DOM 上量的 ——
   * 新页面还没渲染出内容，量到的是 0，于是"位置恢复"永远恢复成顶部。
   * onBeforeRouteLeave 触发时旧 DOM 还在，量到的才是用户真正看到的位置。
   */
  onBeforeRouteLeave(() => {
    save()
  })
  onUnmounted(() => {
    // 兜底：非路由原因卸载（切站、注销）也记一下
    stopRestore()
    window.removeEventListener('meow:tv-focus', onTvFocusEvent)
    window.removeEventListener('pagehide', save)
  })
  // keep-alive 场景（目前没用，留着以防将来给列表页加）
  onActivated(restore)
}

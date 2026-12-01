import { onBeforeUnmount, onMounted, type Ref } from 'vue'

interface SwipeTabsOptions {
  /** 手指向右滑（→ dx>0）：上一个页签 */
  onPrev?: () => void
  /** 手指向左滑（→ dx<0）：下一个页签 */
  onNext?: () => void
  /** 触发所需的最小水平位移，默认 64px（约屏宽 1/6） */
  minDx?: number
  /**
   * 当前是否允许滑动切页。
   * 页签是竖屏专属（横屏用顶栏进入），横屏必须同步禁用，
   * 否则页签已经藏了、左右滑却还能无声切页（2026-12-01）。
   */
  enabled?: () => boolean
}

/**
 * 页面级左右滑动切换页签（2026-11-30）。
 *
 * <p>只监听 touch（鼠标不触发），并且**忽略落在横向可滚动容器里的手势**：
 * 分类胶囊、海报横滑、表格在手机上本来就要左右拖，不加这条判断的话
 * 拖胶囊会顺带切走页签（实测最容易踩的地方）。
 *
 * <p>判定门槛：水平位移 ≥ 64px 且明显大于垂直位移（1.6 倍）——
 * 纵向列表滚动时手指略有横向抖动，不设这个比例会把"往下滑"误判成切页。
 *
 * <p>不调 preventDefault：滑动时页面会跟着滚一点，和主流 App 的观感一致；
 * 调了反而要靠手动恢复滚动位置。
 */
export function useSwipeTabs(el: Ref<HTMLElement | null>, opts: SwipeTabsOptions) {
  const minDx = opts.minDx ?? 64
  let sx = 0
  let sy = 0
  let tracking = false
  let blocked = false

  /** 手势起点是否落在「可以横向滚动」的元素里（含自身） */
  function inHScroll(target: EventTarget | null): boolean {
    const root = el.value
    let n = target as HTMLElement | null
    while (n && n !== root && n.parentElement) {
      const st = getComputedStyle(n)
      if (
        (st.overflowX === 'auto' || st.overflowX === 'scroll') &&
        n.scrollWidth > n.clientWidth + 4
      ) {
        return true
      }
      n = n.parentElement
    }
    return false
  }

  function onStart(e: TouchEvent) {
    if (opts.enabled && !opts.enabled()) {
      tracking = false
      return
    }
    if (e.touches.length !== 1) {
      tracking = false
      return
    }
    blocked = inHScroll(e.target)
    sx = e.touches[0].clientX
    sy = e.touches[0].clientY
    tracking = true
    /*
     * 屏幕左右边缘 40px 内交给浏览器/系统：Chrome 的边缘横滑是"后退"，
     * 从左边开始右滑会被它抢走（实测：片库页右滑直接退到上一个文档，
     * 页面整页重载、window 被重置）。App 内壳（Tauri/TV WebView）没有这个
     * 手势，多这一条判断只是让 Web 端行为一致。
     */
    const edge = Math.min(40, window.innerWidth * 0.12)
    if (sx < edge || sx > window.innerWidth - edge) tracking = false
  }

  function onEnd(e: TouchEvent) {
    if (!tracking || blocked) return
    tracking = false
    const t = e.changedTouches[0]
    if (!t) return
    const dx = t.clientX - sx
    const dy = t.clientY - sy
    if (Math.abs(dx) < minDx || Math.abs(dx) < Math.abs(dy) * 1.6) return
    if (dx > 0) opts.onPrev?.()
    else opts.onNext?.()
  }

  onMounted(() => {
    const n = el.value
    if (!n) return
    n.addEventListener('touchstart', onStart, { passive: true })
    n.addEventListener('touchend', onEnd, { passive: true })
  })

  onBeforeUnmount(() => {
    const n = el.value
    if (!n) return
    n.removeEventListener('touchstart', onStart)
    n.removeEventListener('touchend', onEnd)
  })
}

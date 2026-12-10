import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import VideoPlayer from '../src/components/player/VideoPlayer.vue'
import { __resetPrefsCache, savePrefs } from '../src/stores/prefs'

/**
 * TV 切集后音量掉到最小（2026-12-10 用户实报）。
 *
 * 真机路径：TV 有系统音量桥时，系统音量与元素音量是**相乘**的，
 * 元素音量必须固定 1。切集走 setupSource → 恢复音量时把 `volume.value`
 * （TV 上跟的是系统音量百分比，如 40%）写进元素 → 实际响度 40%×40%=16%，
 * 听感就是"切集后音量变成最小"；按音量键/静音恢复走 applySystemVolume
 * 把元素音量拉回 1 → 又"恢复成切集前的音量"。
 *
 * 锁三处恢复点：setupSource（切集/换线）、onLoaded（metadata）、挂载。
 */
function mountPlayer(props: Record<string, unknown> = {}) {
  return mount(VideoPlayer, { props: { src: '', ...props }, attachTo: document.body })
}

function fakeMedia(wrapper: ReturnType<typeof mountPlayer>, duration = 2400) {
  const v = wrapper.find('video').element as HTMLVideoElement
  Object.defineProperty(v, 'duration', { value: duration, configurable: true })
  Object.defineProperty(v, 'paused', { value: true, configurable: true, writable: true })
  Object.defineProperty(v, 'buffered', { value: { length: 0, end: () => 0 }, configurable: true })
  v.load = () => {}
  return v
}

let sysVol = 40

beforeEach(() => {
  __resetPrefsCache()
  localStorage.clear()
  document.documentElement.removeAttribute('data-tv')
  ;(window as any).__meowTvKeyOwner = false
  sysVol = 40
  ;(window as unknown as { meowTv?: unknown }).meowTv = {
    getVolume: () => sysVol,
    setVolume: (v: number) => {
      sysVol = v
      return true
    },
  }
})

afterEach(() => {
  delete (window as unknown as { meowTv?: unknown }).meowTv
  delete (window as unknown as { __meowVolumeChanged?: unknown }).__meowVolumeChanged
})

describe('TV 切集音量不塌陷', () => {
  it('有系统音量桥时元素音量固定 1（挂载即生效，不是系统音量的 40%）', async () => {
    const w = mountPlayer({ src: 'http://example.test/ep1.m3u8' })
    const v = fakeMedia(w)
    await nextTick()
    expect(v.volume).toBe(1)
    expect(v.muted).toBe(false)
    w.unmount()
  })

  it('切集（换 src）后元素音量仍是 1，不会被写成系统音量百分比', async () => {
    const w = mountPlayer({ src: 'http://example.test/ep1.m3u8' })
    const v = fakeMedia(w)
    await nextTick()
    await w.setProps({ src: 'http://example.test/ep2.m3u8' })
    await nextTick()
    // 关键：0.4 会让 40% 的系统音量再乘一次 → 16%，听感"掉到最小"
    expect(v.volume).toBe(1)
    expect(v.muted).toBe(false)
    w.unmount()
  })

  it('metadata 到达后的恢复点同样不写 0.4', async () => {
    const w = mountPlayer({ src: 'http://example.test/ep1.m3u8' })
    const v = fakeMedia(w)
    v.dispatchEvent(new Event('loadedmetadata'))
    await nextTick()
    expect(v.volume).toBe(1)
    w.unmount()
  })

  it('壳推系统音量只同步滑块，元素音量仍 1', async () => {
    const w = mountPlayer({ src: '' })
    const v = fakeMedia(w)
    await nextTick()
    ;(window as unknown as { __meowVolumeChanged?: (p: number, m: boolean) => void })
      .__meowVolumeChanged?.(70, false)
    await nextTick()
    const slider = w.find('input[aria-label="音量"]').element as HTMLInputElement
    expect(slider.value).toBe('70')
    expect(v.volume).toBe(1)
    w.unmount()
  })

  it('没有系统音量桥（PC/Web）时仍按偏好写元素音量', async () => {
    delete (window as unknown as { meowTv?: unknown }).meowTv
    savePrefs({ volume: 0.3, muted: false })
    const w = mountPlayer({ src: 'http://example.test/ep1.m3u8' })
    const v = fakeMedia(w)
    await nextTick()
    expect(v.volume).toBeCloseTo(0.3, 5)
    w.unmount()
  })

  it('底栏静音后切集仍然静音，取消静音回到静音前音量（不是 100%）', async () => {
    const w = mountPlayer({ src: 'http://example.test/ep1.m3u8' })
    const v = fakeMedia(w)
    await nextTick()

    // 底栏静音：系统音量 0 才是真静音；元素 muted 不置真（粘住会导致有音量没声音）
    await w.find('[aria-label="静音"]').trigger('click')
    expect(sysVol).toBe(0)
    expect(v.muted).toBe(false)

    // 切集：元素音量仍 1、系统音量仍 0 → 依旧静音
    await w.setProps({ src: 'http://example.test/ep2.m3u8' })
    await nextTick()
    expect(v.volume).toBe(1)
    expect(v.muted).toBe(false)
    expect(sysVol).toBe(0)

    // 取消静音：回到静音前的 40，而不是 100（2026-12-08 修过的回归点）
    await w.find('[aria-label="取消静音"]').trigger('click')
    expect(sysVol).toBe(40)
    expect(sysVol).not.toBe(100)
    w.unmount()
  })

  it('TV 上键静音也走系统音量（不再直接翻元素 muted）', async () => {
    document.documentElement.dataset.tv = '1'
    const w = mountPlayer({ src: '' })
    const v = fakeMedia(w)
    await nextTick()
    // 控制栏默认可见时上键归 tv-nav；这里直接断言源码入口一致即可，
    // 行为由上面底栏静音用例覆盖（两者现在都走 toggleMute）。
    const src = readFileSync(
      join(__dirname, '..', 'src', 'components', 'player', 'VideoPlayer.vue'),
      'utf8',
    )
    const at = src.indexOf("case 'ArrowUp':")
    const body = src.slice(at, at + 900)
    expect(body).toContain('toggleMute()')
    expect(body).not.toContain('vv.muted = !vv.muted')
    document.documentElement.removeAttribute('data-tv')
    w.unmount()
  })

  it('接收页「开启声音」走系统音量（元素 muted 解不开系统 0）', async () => {
    sysVol = 0
    const w = mountPlayer({ src: '' })
    fakeMedia(w)
    await nextTick()
    ;(w.vm as unknown as { unmute: () => void }).unmute()
    // 恢复到最近可听音量 50% 兜底，而不是只翻元素 muted
    expect(sysVol).toBe(50)
    w.unmount()
  })
})

describe('直播页换台音量（同类问题）', () => {
  const LIVE = readFileSync(
    join(__dirname, '..', 'src', 'views', 'LiveView.vue'),
    'utf8',
  )

  it('换台恢复音量走 applyElementVolume（系统桥下固定元素 1）', () => {
    const at = LIVE.indexOf('恢复用户音量')
    expect(at).toBeGreaterThan(-1)
    const body = LIVE.slice(at, at + 700)
    expect(body).toContain('applyElementVolume(v)')
    // 旧的直接写 prefs.volume 必须消失（会被系统音量再乘一次）
    expect(body).not.toContain('v.volume = Math.max(0, Math.min(1, p.volume))')
  })

  it('落盘走 saveVolumePref（系统桥下存系统真值，不存恒为 1 的元素音量）', () => {
    expect(LIVE).toContain('function saveVolumePref(')
    expect(LIVE).toContain('saveVolumePref(v)')
    // 直接存元素音量的写法只允许出现在 saveVolumePref 的"无系统桥"兜底分支里
    const legacy = LIVE.split("savePrefs({ volume: v.volume, muted: v.muted }").length - 1
    expect(legacy).toBe(1)
    const fnAt = LIVE.indexOf('function saveVolumePref(')
    const fnBody = LIVE.slice(fnAt, fnAt + 700)
    expect(fnBody).toContain("savePrefs({ volume: v.volume, muted: v.muted }")
  })
})

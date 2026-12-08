import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { mount } from '@vue/test-utils'
import { nextTick } from 'vue'
import VideoPlayer from '../src/components/player/VideoPlayer.vue'
import { __resetPrefsCache } from '../src/stores/prefs'

/**
 * TV 系统音量：静音 → 取消静音不能把宿主音量拉到 100%（2026-12-08 实报）。
 *
 * 真机路径：遥控器音量键直接改 AudioManager，网页只收到 ContentObserver 推来的
 * 数值；播放器静音按钮把系统音量写 0。恢复时必须用"最近可听音量"，
 * 不能拿 volume.value（可能是默认 1 = 100%）兜底。
 */
describe('TV 音量：静音恢复不跳到 100%', () => {
  let setVolume: ReturnType<typeof vi.fn>
  let sysVol: number

  beforeEach(() => {
    __resetPrefsCache()
    localStorage.clear()
    sysVol = 40
    setVolume = vi.fn((v: number) => {
      sysVol = v
    })
    ;(window as unknown as { meowTv?: unknown }).meowTv = {
      getVolume: () => sysVol,
      setVolume,
    }
  })

  afterEach(() => {
    delete (window as unknown as { meowTv?: unknown }).meowTv
    delete (window as unknown as { __meowVolumeChanged?: unknown }).__meowVolumeChanged
  })

  it('遥控器把系统音量压到 0 后，点取消静音恢复到静音前的音量', async () => {
    const w = mount(VideoPlayer, { props: { src: '' }, attachTo: document.body })
    await nextTick()

    // 进页面先对齐系统音量 40
    const muteBtn = w.find('[aria-label="静音"]')
    expect(muteBtn.exists()).toBe(true)
    await muteBtn.trigger('click')
    expect(setVolume).toHaveBeenLastCalledWith(0)

    // 模拟遥控器静音：壳推 0（此时网页已把 muted 置真）
    ;(window as unknown as { __meowVolumeChanged?: (p: number, m: boolean) => void })
      .__meowVolumeChanged?.(0, true)
    await nextTick()
    expect(sysVol).toBe(0)

    const unmuteBtn = w.find('[aria-label="取消静音"]')
    expect(unmuteBtn.exists()).toBe(true)
    await unmuteBtn.trigger('click')

    // 关键：恢复的是 40，不是 100
    expect(setVolume).toHaveBeenLastCalledWith(40)
    expect(setVolume).not.toHaveBeenLastCalledWith(100)
    w.unmount()
  })

  it('遥控器改音量（壳推送）会同步底栏滑块', async () => {
    const w = mount(VideoPlayer, { props: { src: '' }, attachTo: document.body })
    await nextTick()
    ;(window as unknown as { __meowVolumeChanged?: (p: number, m: boolean) => void })
      .__meowVolumeChanged?.(70, false)
    await nextTick()
    const slider = w.find('input[aria-label="音量"]').element as HTMLInputElement
    expect(slider.value).toBe('70')
    w.unmount()
  })

  it('本地写入后 800ms 内的回推不丢，延后落地（否则静音后立刻按音量键会卡在 0）', async () => {
    const w = mount(VideoPlayer, { props: { src: '' }, attachTo: document.body })
    await nextTick()
    await w.find('[aria-label="静音"]').trigger('click')
    ;(window as unknown as { __meowVolumeChanged?: (p: number, m: boolean) => void })
      .__meowVolumeChanged?.(70, false)
    await nextTick()
    // 本地优先窗口内先保持 0
    expect((w.find('input[aria-label="音量"]').element as HTMLInputElement).value).toBe('0')
    // 窗口结束后延后的 70 落地
    await new Promise((r) => setTimeout(r, 900))
    await nextTick()
    expect((w.find('input[aria-label="音量"]').element as HTMLInputElement).value).toBe('70')
    w.unmount()
  })
})

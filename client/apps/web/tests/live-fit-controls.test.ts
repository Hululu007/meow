import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

/**
 * 直播页交互 + 画面模式（2026-11-30 用户口径）。
 *
 * 直播：
 *   ① 非大屏 TV（手机 / PC / 平板）点画面只显隐底栏，**任何形态都不暂停**
 *      （原来竖屏走 togglePlay，点一下直播就停了）；
 *   ② 大屏 TV 不渲染底栏 —— 只保留 OK 呼出「分类-台」、←→ 切线路；
 *   ③ 打开「分类-台」时底栏同步收起；返回/关闭后底栏回来并重排 5 秒计时
 *      （所有关闭路径统一走 closeGuide，各写一遍 showGuide=false 必漏）。
 *
 * 画面：
 *   ④ 六档：100%（原始像素）/ 自适应 / 填充 / 拉伸 / 拉高 / 拉宽，播放页「更多」与
 *      设置页共用同一个偏好键；拉高/拉宽靠元素尺寸而不是 object-fit。
 */
const REPO = join(__dirname, '..', '..', '..', '..')

function read(...parts: string[]): string {
  return readFileSync(join(REPO, ...parts), 'utf8')
}

const live = read('client', 'apps', 'web', 'src', 'views', 'LiveView.vue')
const player = read('client', 'apps', 'web', 'src', 'components', 'player', 'VideoPlayer.vue')
const settings = read('client', 'apps', 'web', 'src', 'views', 'SettingsView.vue')
const prefs = read('client', 'apps', 'web', 'src', 'stores', 'prefs.ts')

describe('直播页：底栏显隐与「分类-台」联动', () => {
  it('大屏 TV 不渲染底栏', () => {
    expect(live).toContain('v-if="!showGuide && !isBigScreenLandscape()"')
    expect(live).toContain("from '@/compat/deviceForm'")
  })

  it('点画面只切底栏显隐，不暂停', () => {
    const at = live.indexOf('function onStageClick()')
    expect(at).toBeGreaterThan(-1)
    const body = live.slice(at, at + 1400)
    // 大屏 TV 没有底栏可切，直接不处理
    expect(body).toContain('if (isBigScreenLandscape()) return')
    expect(body).toContain('hideCtrl()')
    expect(body).toContain('wake()')
    // 关键：不再 togglePlay（直播点一下就停 = 2026-11-28 用户报过的坑）
    expect(body).not.toContain('togglePlay()')
  })

  it('关闭「分类-台」统一走 closeGuide，关完把底栏还回来', () => {
    const at = live.indexOf('function closeGuide()')
    expect(at).toBeGreaterThan(-1)
    const body = live.slice(at, at + 300)
    expect(body).toContain('showGuide.value = false')
    expect(body).toContain('wake()')
    // 各处关闭点都用 closeGuide（打开/关闭函数自身除外）
    const closes = live.split('showGuide.value = false').length - 1
    expect(closes).toBe(1)
    expect(live).toContain("case 'Escape':")
    expect(live).toContain('closeGuide()')
  })
})

describe('直播页：音量 HUD 位置 + 返回按钮与控制栏同步', () => {
  it('音量 HUD 走屏幕右侧、亮度走左侧（对齐左右手势语义）', () => {
    // 原来都居中：调音量时浮层压在画面正中，挡字幕和弹幕（用户截图指出）
    const at = live.indexOf('data-swipe-hint')
    expect(at).toBeGreaterThan(-1)
    const body = live.slice(Math.max(0, at - 400), at + 200)
    expect(body).toContain("swipeHint.kind === 'volume' ? 'right-6 sm:right-10' : 'left-6 sm:left-10'")
    expect(body).not.toContain('left-1/2 top-1/2 -translate-x-1/2')
  })

  it('左上角返回与控制栏（底栏）同步显隐', () => {
    const at = live.indexOf('const showExitFsButton = computed(')
    expect(at).toBeGreaterThan(-1)
    const body = live.slice(at, at + 700)
    // 用户口径：唤出底栏就带出返回，收起一起收走（原来是 !showCtrl，反着来）
    expect(body).toContain('showCtrl.value &&')
    expect(body).not.toContain('!showCtrl.value')
  })
})

describe('画面模式：六档 + 两处共用', () => {
  it('prefs 接受六档并保留旧值兜底', () => {
    expect(prefs).toContain("'original' | 'contain' | 'cover' | 'fill' | 'stretchHigh' | 'stretchWide'")
    expect(prefs).toContain("out.videoFit = 'contain'")
  })

  it('设置页下拉列出六档', () => {
    for (const label of ['100%', '自适应', '填充', '拉伸', '拉高', '拉宽']) {
      expect(settings).toContain(`label: '${label}'`)
    }
  })

  it('播放页「更多」面板也列出六档，并与设置页共用 videoFit', () => {
    const at = player.indexOf('const fitOptions')
    expect(at).toBeGreaterThan(-1)
    const body = player.slice(at, at + 600)
    for (const label of ['100%', '自适应', '填充', '拉伸', '拉高', '拉宽']) {
      expect(body).toContain(`label: '${label}'`)
    }
    expect(player).toContain("savePrefs({ videoFit: v })")
    expect(player).toContain('v-for="o in fitOptions"')
  })

  it('「更多」面板 6 秒无操作自动收起，面板内移动/点击会重置计时', () => {
    expect(player).toContain('function armMoreAutoClose')
    expect(player).toContain('}, 6000)')
    expect(player).toContain('watch(showMore, (v) => {')
    // 面板上的 pointermove / click 都要重置，否则切档切一半被收走
    expect(player).toContain('@pointermove.passive="armMoreAutoClose"')
    expect(player).toContain('@click.stop="armMoreAutoClose"')
  })

  it('拉高/拉宽用元素尺寸，不是 object-fit', () => {
    const at = player.indexOf('const fitStyle')
    expect(at).toBeGreaterThan(-1)
    const body = player.slice(at, at + 400)
    expect(body).toContain("videoFit === 'stretchHigh'")
    expect(body).toContain("height: '100%', width: 'auto'")
    expect(body).toContain("videoFit === 'stretchWide'")
    expect(body).toContain("width: '100%', height: 'auto'")
    // 视频元素要真的绑上 style，否则上面白写
    expect(player).toContain(':style="fitStyle"')
  })
})

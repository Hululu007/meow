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
 *   ④ 五档：自适应 / 填充 / 拉伸 / 拉高 / 拉宽，播放页「更多 → 画面」与
 *      设置页共用同一个偏好键；拉高/拉宽靠元素尺寸而不是 object-fit；
 *   ⑤ 播放页入口折叠成一行「画面：当前档位」，点开才列出档位
 *      （用户口径：对齐「定时电源动作」，不是把五档铺在面板上）。
 */
const REPO = join(__dirname, '..', '..', '..', '..')

function read(...parts: string[]): string {
  return readFileSync(join(REPO, ...parts), 'utf8')
}

const live = read('client', 'apps', 'web', 'src', 'views', 'LiveView.vue')
const player = read('client', 'apps', 'web', 'src', 'components', 'player', 'VideoPlayer.vue')
const settings = read('client', 'apps', 'web', 'src', 'views', 'SettingsView.vue')
const prefs = read('client', 'apps', 'web', 'src', 'stores', 'prefs.ts')
const danmaku = read('client', 'apps', 'web', 'src', 'components', 'player', 'danmaku.ts')

describe('直播页：底栏显隐与「分类-台」联动', () => {
  it('TV 壳横屏且无触摸证据时不渲染底栏（手机例外，2026-12-09）', () => {
    expect(live).toContain('v-if="!showGuide && !tvLandscape"')
    // 手机/平板跑 TV 壳（横屏直播）要保留底栏：没有遥控器 OK 键能呼出控制栏
    const at = live.indexOf('const tvLandscape = computed(')
    expect(at).toBeGreaterThan(-1)
    const expr = live.slice(at, at + 400)
    expect(expr).toContain('isTvEnv()')
    expect(expr).toContain('landscape.value')
    expect(expr).toContain('!enteredAsMobile')
    expect(expr).toContain('!isMobileForm()')
    // 横屏进页的手机形态已变 tv-large，靠"真的触摸过"兜底
    expect(expr).toContain('!pointerSeen.value')
    // 竖屏进页 → 自动转横屏前先记住形态（转完后手机和电视视口可能一样）
    expect(live).toContain('const enteredAsMobile = isMobileForm()')
    expect(live).toMatch(/import \{[^}]*isMobileForm[^}]*\} from '@\/compat\/deviceForm'/)
  })

  it('首次触摸放出底栏时，紧跟的 click 不再 toggle 把它藏掉', () => {
    const at = live.indexOf('function onStagePointerDown(')
    expect(at).toBeGreaterThan(-1)
    const down = live.slice(at, at + 900)
    expect(down).toContain('firstTouchRevealAt = Date.now()')
    const clickAt = live.indexOf('function onStageClick()')
    expect(clickAt).toBeGreaterThan(-1)
    const click = live.slice(clickAt, clickAt + 900)
    expect(click).toContain('firstTouchRevealAt')
    expect(click).toContain('wake()')
  })

  it('点画面只切底栏显隐，不暂停', () => {
    const at = live.indexOf('function onStageClick()')
    expect(at).toBeGreaterThan(-1)
    const body = live.slice(at, at + 2200)
    // TV 横屏没有底栏可切，直接不处理
    expect(body).toContain('if (tvLandscape.value) return')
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
    // 2026-12-04 进一步对齐点播：改成左右各占 1/3 并居中于该区域
    const at = live.indexOf('data-swipe-hint')
    expect(at).toBeGreaterThan(-1)
    const body = live.slice(Math.max(0, at - 400), at + 200)
    expect(body).toContain("swipeHint.kind === 'brightness' ? 'left-0' : 'right-0'")
    expect(body).toContain('w-1/3')
    expect(body).not.toContain('left-1/2 top-1/2 -translate-x-1/2')
  })

  it('左上角返回与控制栏同步显隐，点击是离开直播页', () => {
    const at = live.indexOf('const showLiveBackBtn = computed(')
    expect(at).toBeGreaterThan(-1)
    const body = live.slice(at, at + 700)
    // 判据复用点播：TV 壳 + 大屏横屏 + 没见过指针 → 不给（遥控器有 BACK）
    expect(body).toContain('showPlayerBackButton(isTvEnv(), pointerSeen.value, isBigScreenLandscape())')
    // 用户口径：唤出底栏就带出返回，收起一起收走
    expect(body).toContain('showCtrl.value &&')
    // 点击必须是离开直播页，不是「退出全屏」（2026-12-01 用户报返回无效）
    const t = live.indexOf('v-if="showLiveBackBtn"')
    expect(t).toBeGreaterThan(-1)
    expect(live.slice(t, t + 900)).toContain('@click.stop="leaveLive"')
    expect(live).not.toContain('showExitFsButton')
  })
})

describe('画面模式：五档 + 两处共用', () => {
  it('prefs 只保留五档，旧值 original 回落 contain', () => {
    expect(prefs).toContain("videoFit: 'contain' | 'cover' | 'fill' | 'stretchHigh' | 'stretchWide'")
    expect(prefs).not.toContain("'original' |")
    expect(prefs).toContain(
      "if (!['contain', 'cover', 'fill', 'stretchHigh', 'stretchWide'].includes(out.videoFit)) {",
    )
    expect(prefs).toContain("out.videoFit = 'contain'")
  })

  it('设置页下拉列出五档', () => {
    for (const label of ['自适应', '填充', '拉伸', '拉高', '拉宽']) {
      expect(settings).toContain(`label: '${label}'`)
    }
    // 只查 fitOptions 这一段（页面别处也有 100% 的档位，例如不透明度）
    const at = settings.indexOf('const fitOptions')
    const body = settings.slice(at, settings.indexOf('const layoutOptions'))
    expect(body).not.toContain("label: '100%'")
  })

  it('播放页「更多 → 画面」也列出五档，并与设置页共用 videoFit', () => {
    const at = player.indexOf('const fitOptions')
    expect(at).toBeGreaterThan(-1)
    const body = player.slice(at, at + 700)
    for (const label of ['自适应', '填充', '拉伸', '拉高', '拉宽']) {
      expect(body).toContain(`label: '${label}'`)
    }
    expect(body).not.toContain("label: '100%'")
    expect(player).toContain("savePrefs({ videoFit: v })")
    expect(player).toContain('v-for="o in fitOptions"')
  })

  it('画面入口折叠成一行，点开才列出档位（对齐「定时电源动作」）', () => {
    // 用户明确否决了「五档一直铺在面板顶上」和「面板 6 秒自动收起」
    expect(player).toContain('const fitMenu = ref(false)')
    expect(player).toContain('function toggleFitMenu()')
    expect(player).toContain('画面：{{ fitLabel }}')
    expect(player).toContain('@click.stop="toggleFitMenu"')
    expect(player).toContain('<div v-if="fitMenu"')
    expect(player).not.toContain('armMoreAutoClose')
    expect(player).not.toContain('moreTimer')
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

  it('视频居中：拉高/拉宽缩出来的空边左右（上下）对称，不堆成单侧黑块', () => {
    // 用户实报：21:9 容器里 16:9 片源选「拉高」，黑边全堆在右侧
    const at = player.indexOf('ref="stage"')
    expect(at).toBeGreaterThan(-1)
    expect(player.slice(at, at + 200)).toContain(
      'class="absolute inset-0 flex items-center justify-center"',
    )
  })

  it('画面模式只改视频元素，弹幕层仍是容器满幅（比例不受影响）', () => {
    // 弹幕容器是 stage 里的绝对定位覆盖层，canvas 按容器尺寸绘制；
    // 拉伸/拉高只作用于 <video>，绝不能跟着变形（用户口径 2026-11-30）
    expect(danmaku).toContain("'position:absolute'")
    expect(danmaku).toContain("this.canvas.style.cssText = 'display:block;width:100%;height:100%'")
    expect(player).toContain('new DanmakuRenderer(s')
    expect(player.split(':style="fitStyle"').length - 1).toBe(1)
  })
})

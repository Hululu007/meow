import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

/**
 * 直播页返回键与桌面窗口控件重叠（issue #22 第 1 条，2026-12-02）。
 *
 * 现象：Windows PC 进直播页，左上角「返回」点不动，实际点到的是关闭/最小化。
 *
 * 根因：Tauri 壳在播放页与直播页挂 `DesktopTopChrome`，左上角
 * `left-2 top-2 w-24 h-9` 是红黄绿的常驻热区（悬停才显形，opacity-0 时
 * 依然吃 pointerdown）；直播页返回键原本也在 `left-4`，正好落在热区里。
 * 点播页顶栏用 `isDesktopShell() ? 'pl-24'` 让开了，直播页两个悬浮按钮漏了。
 *
 * 本测试锁住：桌面壳下返回键右移到 7rem（窗口控件热区右缘 104px 之外）。
 */
const REPO = join(__dirname, '..', '..', '..', '..')

function read(...parts: string[]): string {
  return readFileSync(join(REPO, ...parts), 'utf8')
}

const live = read('client', 'apps', 'web', 'src', 'views', 'LiveView.vue')
const chrome = read(
  'client',
  'apps',
  'web',
  'src',
  'components',
  'layout',
  'DesktopTopChrome.vue',
)

describe('直播页返回键：桌面壳避开窗口控件热区', () => {
  it('桌面窗口控件热区仍在左上角（前提没变）', () => {
    // 热区从 left-2 起、宽 w-24 → 右缘 8+96=104px；返回键 7rem=112px 才清得开
    expect(chrome).toContain('fixed left-2 top-2 z-[210] h-9 w-24')
  })

  it('按桌面壳身份切换返回键水平位置，而不是写死 left-4', () => {
    expect(live).toContain("import { isDesktopShell } from '@/compat/shell'")
    expect(live).toContain('const backBtnLeft = computed(')
    expect(live).toContain('isDesktopShell()')
    // 与点播页顶栏同款 pl-24（6rem），不是随手给的 7rem/8rem
    expect(live).toContain("'left-[calc(6rem+env(safe-area-inset-left))]'")
  })

  it('空态与播放中两个悬浮返回键都绑定 backBtnLeft', () => {
    // 两个按钮（!current 空态 + showLiveBackBtn 播放中）都必须用动态 class
    expect(live.split(':class="backBtnLeft"').length - 1).toBe(2)
  })

  it('不再在按钮上写死 left-[calc(1rem…)]', () => {
    // 写死会绕过桌面壳让位；只允许出现在 backBtnLeft 计算式里
    const hardcoded = live.split(
      'left-[calc(1rem+env(safe-area-inset-left))] sm:left-[calc(1.25rem+env(safe-area-inset-left))]',
    ).length - 1
    expect(hardcoded).toBe(1)
  })
})

import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * iOS 拖拽边界（2026-12-06 用户实报）：
 *   首页/历史拖拽时顶部、底部出现黑块，顶栏跟着被拽下去。
 *
 * 根因：WKWebView 的 UIScrollView 默认纵向回弹，越界区域露出
 * `scrollView.backgroundColor`（壳里设的是 .black）；sticky 顶栏在
 * overscroll 时顶不住。网页自己已有一套下拉刷新（HomeView touchmove
 * 撑高指示条），壳不需要再回弹。
 *
 * 门禁内容：
 *  1. 壳关纵向回弹（否则黑块必现，测不出来只能靠源码锁）；
 *  2. html 也画主题底色（浅色主题/浏览器越界兜底）；
 *  3. iOS 的 viewport-fit=cover 仍在（安全区不为 0 才不会有额外黑边）；
 *  4. 顶栏保持 sticky、下拉指示条仍在（别为了修黑块把交互删掉）。
 */
const WEB = join(__dirname, '..')
const ROOT = join(WEB, '..', '..', '..')
const read = (p: string) => readFileSync(p, 'utf8').replace(/\r\n/g, '\n')

describe('iOS 越界/回弹不再露黑块', () => {
  it('WKWebView 关掉纵向回弹（黑块与顶栏被拽走的根因）', () => {
    const swift = read(join(ROOT, 'client', 'apps', 'ios', 'Meow', 'WebView.swift'))
    expect(swift).toContain('view.scrollView.bounces = false')
    expect(swift).toContain('view.scrollView.alwaysBounceVertical = false')
  })

  it('html 也画主题底色 + 截断越界链', () => {
    const tokens = read(join(WEB, 'src', 'styles', 'tokens.css'))
    const i = tokens.indexOf('html,\nbody,\n#app')
    expect(i).toBeGreaterThan(-1)
    const block = tokens.slice(i, i + 900)
    expect(block).toContain('html {')
    expect(block).toContain('background: var(--color-base)')
    expect(block).toContain('overscroll-behavior-y: none')
  })

  it('iOS 仍然 viewport-fit=cover（安全区非 0）', () => {
    const html = read(join(WEB, 'index.html'))
    expect(html).toContain('viewport-fit=cover')
  })

  it('顶栏仍是 sticky、首页下拉指示条仍在（交互不能被修没了）', () => {
    const header = read(join(WEB, 'src', 'components', 'layout', 'AppHeader.vue'))
    expect(header).toContain('app-header sticky top-0')
    const home = read(join(WEB, 'src', 'views', 'HomeView.vue'))
    expect(home).toContain('松开刷新首页')
    expect(home).toContain('onPullStart')
  })
})

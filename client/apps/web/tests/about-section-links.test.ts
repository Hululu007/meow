/**
 * 关于分区（2026-12-04 用户口径）：
 *  · 「版本历史」恢复为**应用内弹框**（之前被改成打开网页）；
 *  · 弹框头部原来的 GitHub 图标换成日志图标，点击打开文档站完整历史；
 *  · 底部那行说明文字删掉，换成默认折叠的「当前版本升级内容」；
 *  · 桌面端外链仍走系统浏览器（Tauri WebView2 不支持 window.open(_blank)）。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const view = readFileSync(join(SRC, 'views', 'SettingsView.vue'), 'utf8')
const dialog = readFileSync(join(SRC, 'components', 'common', 'AboutDialog.vue'), 'utf8')
const sec = (() => {
  const at = view.indexOf('data-sec="about"')
  expect(at, '找不到关于分区').toBeGreaterThan(-1)
  return view.slice(at, at + 3200)
})()

describe('关于分区', () => {
  it('外链常量指向站点/仓库', () => {
    expect(view).toContain("'https://github.com/upchr/meow'")
    expect(view).toContain("'https://upchr.github.io/meow/'")
    expect(view).toContain("'https://upchr.github.io/meow/reference/changelog.html'")
  })

  it('版本历史按钮打开应用内弹框，而不是跳网页', () => {
    expect(sec).toContain('@click="aboutOpen = true"')
    expect(view).toContain('<AboutDialog')
    expect(view).toContain(':open="aboutOpen"')
    expect(view).toContain('@open-changelog="openChangelog"')
  })

  it('底部说明文字已删除，换成默认折叠的「本版更新」短按钮', () => {
    expect(sec).not.toContain('教程与版本历史在文档站')
    expect(sec).toContain('本版更新')
    expect(sec).toContain('@click="toggleAboutNotes"')
    expect(view).toContain('const aboutNotesOpen = ref(false)')
    // 按当前版本号取，不拿别的版本顶替
    expect(view).toContain('list.find((x) => x.version === want)')
    // 展开区 TV 可滚
    expect(sec).toContain('data-tv-scroll')
  })

  it('弹框：只显示最近 10 条，头部是「全部日志」入口', () => {
    expect(dialog).toContain('<Teleport to="body">')
    expect(dialog).toContain('data-tv-scope')
    expect(dialog).toContain('data-tv-scroll')
    expect(dialog).toContain('__meowTvFocus')
    expect(dialog).toContain("emit('open-changelog')")
    // 最近 10 条 + 更早的引导去「全部日志」
    expect(dialog).toContain('versions.slice(0, 10)')
    expect(dialog).toContain('全部日志')
    expect(dialog).toContain('更早版本的说明请点右上「全部日志」查看')
    // 旧 GitHub 图标的 path 不该再出现
    expect(dialog).not.toContain('M8 0C3.58 0 0 3.58 0 8c0 3.54')
  })

  it('桌面端走壳命令，不用 window.open 当唯一路径', () => {
    const at = view.indexOf('async function openExternal')
    expect(at).toBeGreaterThan(-1)
    const body = view.slice(at, at + 1200)
    expect(body).toContain("tauriInvoke('desktop_open_url'")
    expect(body).toContain('if (desktop)')
  })

  it('旧的常驻 AboutDialog 已改成按 open 挂载', () => {
    expect(dialog).toContain('open: boolean')
    expect(dialog).toContain('v-if="open"')
    expect(view).not.toContain('showAbout')
  })
})

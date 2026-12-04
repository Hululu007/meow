/**
 * 关于分区：三个外链入口 + 桌面端走系统浏览器（issue #22，2026-12-02）。
 *
 * 用户口径：
 *  · 版本历史按钮跳文档站 changelog.html；
 *  · 教程指南跳站点首页（2026-12-04 用户改成 https://upchr.github.io/meow/）；
 *  · 项目主页保持；
 *  · 桌面端必须能真正唤起浏览器（Tauri WebView2 不支持 window.open(_blank)）。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const view = readFileSync(join(SRC, 'views', 'SettingsView.vue'), 'utf8')
const sec = (() => {
  const at = view.indexOf('data-sec="about"')
  expect(at, '找不到关于分区').toBeGreaterThan(-1)
  return view.slice(at, at + 1800)
})()

describe('关于分区：外链入口', () => {
  it('三个链接的常量指向文档站/仓库', () => {
    expect(view).toContain("'https://github.com/upchr/meow'")
    expect(view).toContain("'https://upchr.github.io/meow/'")
    expect(view).toContain("'https://upchr.github.io/meow/reference/changelog.html'")
  })

  it('分区里三个按钮各自绑定', () => {
    expect(sec).toContain('@click="openGuide"')
    expect(sec).toContain('@click="openChangelog"')
    expect(sec).toContain('@click="openProjectPage"')
  })

  it('桌面端走壳命令，不再用 window.open 当唯一路径', () => {
    const at = view.indexOf('async function openExternal')
    expect(at).toBeGreaterThan(-1)
    const body = view.slice(at, at + 1200)
    expect(body).toContain("tauriInvoke('desktop_open_url'")
    expect(body).toContain('if (desktop)')
  })

  it('旧的内嵌关于弹窗已移除（改为外链）', () => {
    expect(view).not.toContain('<AboutDialog')
    expect(view).not.toContain('showAbout')
  })
})

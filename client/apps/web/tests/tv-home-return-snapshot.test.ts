import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

/**
 * 2026-12-07 TV 首页返回位置修复（方案 A）：
 * TV 去设置必须把焦点移到顶栏，页面已被焦点滚动带回顶部；离开时保存的
 * top 已是 0、焦点是顶部分类胶囊，返回后焦点恢复又把滚动覆盖回顶部。
 * 现在首页启用「内容焦点快照」：焦点在卡片上时记录最后位置，离开时
 * 若焦点不在内容区就用这份快照恢复。
 */
const ROOT = join(__dirname, '..')
const read = (rel: string) => readFileSync(join(ROOT, rel), 'utf8')

describe('TV 首页：内容焦点快照', () => {
  const restore = read('src/composables/useReturnRestore.ts')
  const home = read('src/views/HomeView.vue')

  it('首页 opt-in 传 contentSelector（其他页面行为不变）', () => {
    expect(home).toContain("useReturnRestore('home', { contentSelector: '.poster-card' })")
  })

  it('焦点落在内容区时持续记录 top + 焦点路径，带时效', () => {
    expect(restore).toContain('lastContent')
    expect(restore).toContain("window.addEventListener('meow:tv-focus', onTvFocusEvent)")
    expect(restore).toContain('contentTtlMs')
    expect(restore).toContain('el.closest(opts.contentSelector)')
    expect(restore).toContain('lastContent = { top, focus: focusPath(el)')
  })

  it('只往更深更新（上翻去顶栏时不覆盖快照）', () => {
    expect(restore).toContain('top + 8 < lastContent.top')
  })

  it('离开时焦点不在内容区才用快照（PC 无 tv-focus，行为不变）', () => {
    expect(restore).toContain('if (opts.contentSelector && lastContent')
    expect(restore).toContain('const inContent =')
    expect(restore).toContain('if (!inContent && lastContent.top > 0)')
    expect(restore).toContain('top = lastContent.top')
  })

  it('恢复焦点只允许落回内容区，避免 nth-child 命中顶栏又拽回顶部', () => {
    expect(restore).toContain('target.closest(opts.contentSelector)')
  })

  it('监听在卸载时移除', () => {
    expect(restore).toContain("window.removeEventListener('meow:tv-focus', onTvFocusEvent)")
  })
})

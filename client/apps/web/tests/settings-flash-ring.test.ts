/**
 * 分区高亮环不许被滚动容器裁掉（2026-12-04 用户截图：首/尾卡片边界被切）。
 *
 * 原来用 outline + outline-offset 向外扩 4px；滚到顶/底时超出容器边界被裁。
 * 改成双层环：border(accent) 外层 + ::after 内缩环（内层），不用 outline ——
 * 老内核 outline 不跟随圆角（投影仪踩过）。两圈都在元素内，永不裁切。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'tokens.css'), 'utf8')

describe('设置页分区高亮', () => {
  it('双层环：border 外层 + ::after 内层，不用 outline（老内核圆角坑）', () => {
    const at = css.indexOf('.set-card.is-flashing')
    expect(at).toBeGreaterThan(-1)
    const body = css.slice(at, at + 900)
    // 外层 = 卡片边框变 accent
    expect(body).toContain('border-color: var(--color-accent)')
    // 内层 = ::after 内缩环（inset 4px，圆角继承），永不裁切
    expect(body).toContain('.set-card.is-flashing::after')
    expect(body).toContain('inset: 4px')
    expect(body).toContain('pointer-events: none')
    // outline 在老内核不跟随圆角 —— 整条规则里不许再出现
    expect(body).not.toContain('outline')
  })
})

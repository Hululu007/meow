/**
 * 分区高亮环不许被滚动容器裁掉（2026-12-04 用户截图：首/尾卡片边界被切）。
 *
 * 原来用 outline + outline-offset 向外扩 4px；滚到顶/底时超出容器边界被裁。
 * 改成双层内缩环：border(accent) + outline 内缩 4px，两圈都在元素内，永不裁切。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'tokens.css'), 'utf8')

describe('设置页分区高亮', () => {
  it('双层环且全部内缩（外扩会被滚动容器裁掉）', () => {
    const at = css.indexOf('.set-card.is-flashing')
    expect(at).toBeGreaterThan(-1)
    const body = css.slice(at, at + 500)
    // 外层 = 卡片边框变 accent；内层 = outline 内缩，两圈都在元素内
    expect(body).toContain('outline: 2px solid var(--color-accent)')
    expect(body).toContain('outline-offset: -4px')
    expect(body).toContain('border-color: var(--color-accent)')
    // 不允许再出现向外扩的写法
    expect(body).not.toContain('outline-offset: 2px')
    expect(body).not.toContain('box-shadow: inset')
  })
})

/**
 * 分区高亮环不许被滚动容器裁掉（2026-12-04 用户截图：首/尾卡片边界被切）。
 *
 * 原来用 outline + outline-offset 向外扩 4px；滚到顶/底时超出容器边界被裁。
 * 改成 inset box-shadow：贴着卡片内沿画，永不裁切。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const css = readFileSync(join(__dirname, '..', 'src', 'styles', 'tokens.css'), 'utf8')

describe('设置页分区高亮', () => {
  it('用内阴影而不是外扩 outline', () => {
    const at = css.indexOf('.set-card.is-flashing')
    expect(at).toBeGreaterThan(-1)
    const body = css.slice(at, at + 500)
    expect(body).toContain('box-shadow: inset 0 0 0 2px var(--color-accent)')
    expect(body).not.toContain('outline: 2px solid')
    expect(body).not.toContain('outline-offset')
  })
})

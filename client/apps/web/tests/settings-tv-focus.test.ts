/**
 * 设置页 TV 焦点细节（2026-12-04，.77 真机报障）。
 *
 * 用户原话：
 *  1.「设置页底部搜索框 TV 聚焦显示不对，是一个长方形，其他输入框/按钮聚焦是圆角外圈」；
 *  2.「展开、收缩聚焦 符合 tv 聚焦规范吗」。
 *
 * 焦点框是 tv-nav 画的 **box-shadow**（不写死 border-radius，自动跟随元素自身圆角）。
 * 所以「长方形」的根因是那个 input 自己没圆角：搜索框自身 bg-transparent、
 * 圆角在外层容器上，聚焦到 input 就画成了直角。
 *
 * 折叠按钮除了圆角，还要处理「收起时焦点在里面的控件上」——
 * 那些控件被 v-if 移除后 tv-nav 只能靠 MutationObserver 兜底重选，
 * 落点不可控（实测会跳回分区第一项，遥控器像自己跑了）。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const view = readFileSync(join(SRC, 'views', 'SettingsView.vue'), 'utf8')

describe('设置页 TV 焦点', () => {
  it('搜索框自身带圆角（否则焦点环是长方形）', () => {
    // 圆角必须在 input 自己身上：焦点环跟随元素圆角，外层容器的圆角不参与
    expect(view).toContain(
      'w-full rounded-full bg-transparent text-sm text-ink outline-none placeholder:text-ink-3',
    )
  })

  it('收起「高级选项」时把焦点送回折叠按钮', () => {
    const at = view.indexOf('function toggleImportAdvanced()')
    expect(at, '找不到 toggleImportAdvanced').toBeGreaterThan(-1)
    const body = view.slice(at, at + 900)
    expect(body, '展开时不迁移，收起时必须迁移').toContain('if (willShow) return')
    expect(body, '收起后没有调用 __meowTvFocus').toContain('__meowTvFocus')
    expect(body, '没有等 DOM 更新就找按钮').toContain('nextTick')
    // 折叠按钮本身要有 ref，迁移才有落点
    expect(view).toContain('ref="importAdvBtn"')
  })

  it('折叠按钮与其它按钮同级圆角（rounded-md，不是 4px 的 rounded）', () => {
    const at = view.indexOf('ref="importAdvBtn"')
    expect(at).toBeGreaterThan(-1)
    const line = view.slice(at, at + 240)
    expect(line).toContain('rounded-md')
  })
})

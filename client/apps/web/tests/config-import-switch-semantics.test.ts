/**
 * 源导入：切换为主、并入为辅（issue #22，2026-12-02）。
 *
 * 背景：CatVod / Fongmi / 影视仓 的模型里，一份配置 = 一个整体包
 * （顶层 spider jar + sites）。导入 = 换整份配置；没有「两份配置真正合并」。
 *
 * 我们原来默认「追加」，且多仓切仓 / 历史回填也走追加，造成两个问题：
 *  1. 切仓实际是合并：同 key 冲突默认留旧的，看起来像没切；
 *  2. 两份各带顶层 jar 时只能留一个，第二份依赖自己 jar 的站静默失效。
 *
 * 现在的契约：
 *  · 默认 importMode = replace（切换）；
 *  · 多仓「切到这个仓」与历史点击都强制 replace；
 *  · 并入模式必须提示顶层 jar 不会被更换（除非勾选覆盖）。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const SRC = join(__dirname, '..', 'src')
const view = readFileSync(join(SRC, 'views', 'SettingsView.vue'), 'utf8')

function fnBody(name: string, size = 400): string {
  const at = view.indexOf(name)
  expect(at, `找不到 ${name}`).toBeGreaterThan(-1)
  return view.slice(at, at + size)
}

describe('源导入：切换为主、并入为辅', () => {
  it('默认是切换（替换），不再是追加', () => {
    expect(view).toContain("const importMode = ref<ImportMode>('replace')")
  })

  it('多仓切仓强制 replace（否则同 key 冲突留旧，看起来没切）', () => {
    expect(fnBody('async function importDepotEntry')).toContain("importMode.value = 'replace'")
  })

  it('历史点击强制 replace（历史是切回整份配置，不是并入）', () => {
    expect(fnBody('async function pickImportHistory')).toContain("importMode.value = 'replace'")
  })

  it('并入模式明确提示顶层 jar 不更换', () => {
    expect(view).toContain('并入不会更换顶层 jar')
    expect(view).toContain('切换（替换）')
    expect(view).toContain('并入（追加）')
  })
})

/**
 * 源导入优化 1~8（issue #22，2026-12-02）。
 *
 * 1 站点级相对 jar 绝对化；2 预览暴露顶层 jar；3 jar 冲突禁用并入；
 * 4 历史标「使用中」；5 单站移除；6 可选的整表替换；7 api 变化时清健康记录；
 * 8 预览提示 py/js 运行时缺口。
 *
 * 全部是源码级契约：这些行为藏在导入/历史/站点明细里，typecheck 发现不了。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const REPO = join(__dirname, '..', '..', '..', '..')
const view = readFileSync(
  join(REPO, 'client', 'apps', 'web', 'src', 'views', 'SettingsView.vue'),
  'utf8',
)
const api = readFileSync(
  join(REPO, 'client', 'apps', 'web', 'src', 'api', 'index.ts'),
  'utf8',
)
const history = readFileSync(
  join(REPO, 'client', 'apps', 'web', 'src', 'components', 'common', 'SourceHistoryDialog.vue'),
  'utf8',
)
const server = readFileSync(
  join(REPO, 'server', 'host', 'src', 'shared', 'ApiServer.java'),
  'utf8',
)

describe('源导入优化 1~8', () => {
  it('1 站点级相对 jar 会补成绝对 URL', () => {
    expect(server).toContain('if ("jar".equals(k) && v instanceof String)')
    expect(server).toContain('resolveUrl(configBase, j.substring(2))')
  })

  it('2 预览暴露顶层 jar 与 py/js 数量', () => {
    expect(server).toContain('.put("importedSpider", importedSpider)')
    expect(server).toContain('.put("localSpider", localSpider)')
    expect(server).toContain('.put("pySites", pySites)')
    expect(api).toContain('importedSpider?: string')
    expect(view).toContain('cfgPreview.importedSpider')
  })

  it('3 顶层 jar 不同时，点「并入」自动改用配置的 jar（不再禁用）', () => {
    expect(view).toContain('const mergeBlocked = computed(')
    expect(view).toContain('if (mergeBlocked.value) cfgReplaceSpider.value = true')
    expect(view).toContain('并入（换用新 jar）')
    // 禁用 + "请先勾选下方开关"那套自相矛盾的交互必须消失（2026-12-04）
    expect(view).not.toContain(':disabled="mergeBlocked"')
    expect(view).not.toContain('已禁用「并入」')
  })

  it('4 历史能标出「使用中」', () => {
    expect(server).toContain('saved.put("_activeUrl", url)')
    expect(server).toContain('o.put("active", active.equals')
    expect(history).toContain('使用中')
  })

  it('5 站点明细可以移除配置里的站（有备份、内置站删不到）', () => {
    expect(server).toContain('"/api/config/site/remove"')
    expect(server).toContain('private static int removeConfigSite(')
    expect(server).toContain('配置里没有这个站（内置站不能删）')
    expect(api).toContain('export async function removeConfigSite(')
    expect(view).toContain('async function removeSite(')
    expect(view).toContain('@click="removeSite(s)"')
  })

  it('6 切换时可同时替换解析/规则等表（lives 除外）', () => {
    expect(server).toContain('CONFIG_TABLES_TO_REPLACE_ON_SWITCH')
    expect(server).toContain('if (!isMerge && replaceTables)')
    expect(api).toContain('replaceTables?: boolean')
    expect(view).toContain('v-model="cfgReplaceTables"')
  })

  it('7 key 不变但 api 变了时清掉旧的健康/停用记录', () => {
    expect(server).toContain('pruneHealthForChangedApi(existingSites')
    expect(server).toContain('private static void pruneHealthKeys(')
  })

  it('8 预览提示 py/js 需要 pyrt / drpy', () => {
    expect(view).toContain('分别需要 pyrt / drpy 运行时')
  })
})

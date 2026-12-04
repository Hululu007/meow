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

  it('3 顶层 jar 不同时禁用「并入」，并在下方给两条出路', () => {
    expect(view).toContain('const mergeBlocked = computed(')
    expect(view).toContain(':disabled="mergeBlocked"')
    expect(view).toContain('并入（需换 jar）')
    // 不能只禁用不给路：提示必须同时指出「切换」与「高级选项里的 jar」
    expect(view).toContain('这份配置的 jar 与本地不同：并入会保留本地 jar')
    expect(view).toContain('「高级选项」勾上「用这份配置的 jar」')    // 提交路径也要挡（键盘/脚本可以绕过 disabled 的按钮）
    expect(view).toContain("if (importMode.value === 'merge' && mergeBlocked.value)")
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

  /*
   * 2026-12-04 用户口径：「这俩复选框到底管什么」。
   * 预览卡上一次摆 4 个决策点信息过载；jar 与附加表收进高级折叠，默认只看
   * 「怎么导入」+ 一句后果（切仓时 jar 已自动勾选，普通用户不用打开）。
   */
  it('9 jar / 附加表默认收进「高级选项」', () => {
    expect(view).toContain('const showImportAdvanced = ref(false)')
    expect(view).toContain('高级选项（jar / 附加表）')
    const start = view.indexOf('v-if="showImportAdvanced"')
    expect(start, '找不到高级选项的 v-if').toBeGreaterThan(-1)
    const end = view.indexOf('⓷ 这样并会', start)
    expect(end, '找不到「这样并会」分界').toBeGreaterThan(start)
    const block = view.slice(start, end)
    expect(block, 'jar 复选框不在高级选项里').toContain('v-model="cfgReplaceSpider"')
    expect(block, '附加表复选框不在高级选项里').toContain('v-model="cfgReplaceTables"')
  })
  /*
   * 2026-12-04 用户口径：「jar、清单勾选是否设置为默认勾选」。
   * 切换是整份替换，站点和 jar 必须成套 —— 两边 jar 不同时默认跟配置，
   * 用户可在高级选项取消；同一份配置重复导入（jar 相同）时不动它。
   */
  it('10 切换且两边 jar 不同：预览后默认勾上「用这份配置的 jar」', () => {
    expect(view).toContain(
      "importMode.value === 'replace' && pv.importedSpider && pv.localSpider && !pv.spiderSame",
    )
    expect(view).toContain('cfgReplaceSpider.value = true')
    // 折叠摘要要如实反映全局表状态，不能写死"保留本地"
    expect(view).not.toContain('解析/规则等表：保留本地')
    expect(view).toContain("cfgReplaceTables ? '整表覆盖' : '保留本机'")
  })

  /*
   * 2026-12-04 用户口径：「附加表什么内容、作用没看懂，不知道什么时间勾」。
   * 文案必须同时给出：八张表的名字、不勾/勾各发生什么、什么时候才勾，
   * 以及「ext 不在这里」（用户把它和站点 ext 搞混过）。
   */
  it('11 附加表的说明写清内容、两种结果与勾选时机', () => {
    expect(view).toContain('整表覆盖「解析 / 规则 / hosts / DoH」等 8 张全局表')
    expect(view).toContain('parses · rules · hosts · doh · headers · ads · proxy · flags')
    expect(view).toContain('保留本机已有的，本机缺的仍会自动补上')
    expect(view).toContain('用这份配置里的表整张替换')
    expect(view).toContain('只有换到另一家源、新站点解析全不通')
    expect(view).toContain('站点自己的 ext（域名池）跟着站点走，不在这个开关里')
  })
})

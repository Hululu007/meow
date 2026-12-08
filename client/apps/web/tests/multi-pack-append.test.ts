import { describe, it, expect } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

/**
 * 2026-12-08 多包追加（方案 3）门禁。
 *
 * 目标：任意源包（自带顶层 jar + 站点 jar + 自己的全局表）通过「并入」
 * 叠加到当前配置后，每个包的站点仍按它自己的 jar/表工作；替换行为不变。
 * 这里锁住关键落点，防止后续重构把某一段删掉导致“能导入、一半站坏”。
 */
const ROOT = join(__dirname, '..')
const REPO = join(__dirname, '..', '..', '..', '..')
const read = (rel: string) => readFileSync(join(ROOT, rel), 'utf8')
const readRepo = (rel: string) => readFileSync(join(REPO, rel), 'utf8')

describe('多包追加：数据层', () => {
  const server = readRepo('server/host/src/shared/ApiServer.java')

  it('追加包快照写入 _packs，站点标 _pack，顶层 jar 下放到站点', () => {
    expect(server).toContain('private static String packIdFor(')
    expect(server).toContain('private static JSONObject snapshotPack(')
    expect(server).toContain('saved.put("_packs", packs)')
    expect(server).toContain('out.put("_pack", packId)')
    expect(server).toContain('out.put("jar", packJar)')
    expect(server).toContain('saved.remove("_packs")')
  })

  it('预览给出 stampCount/ownJarCount/packTables，供 UI 说明', () => {
    expect(server).toContain('.put("stampCount", stampCount)')
    expect(server).toContain('.put("ownJarCount", ownJarCount)')
    expect(server).toContain('.put("packTables", packTables)')
    expect(server).toContain('.put("packJvmOnly"')
  })

  it('检查更新按包过滤，不把其他包的站算成 removed', () => {
    expect(server).toContain('String checkPackId = packIdFor(cfgBase)')
    expect(server).toContain('boolean samePack = checkPack != null ? checkPackId.equals(sp) : sp.isEmpty()')
    expect(server).toContain('.put("tablesChanged", tablesChanged)')
    // 追加包下放的 jar 不能被当成“每站都有更新”
    expect(server).toContain('if (newJar.isEmpty()) newJar = fresh.optString("spider", "")')
  })

  it('TV 同步合并后的 saved，而不是新包原文', () => {
    expect(server).toContain('platform.Bridge.notifyConfigImported(saved.toString(), url, !isMerge)')
    expect(server).toContain('if (isMerge) absolutizeSavedJars(saved)')
  })

  it('追加包的 lives 并入（按 url 去重）', () => {
    expect(server).toContain('JSONArray packLives = packSnap.optJSONArray("lives")')
    expect(server).toContain('seenLive.add(u)')
  })

  it('包清单 / 卸载 / 导出接口', () => {
    expect(server).toContain('"/api/config/packs"')
    expect(server).toContain('"/api/config/packs/remove"')
    expect(server).toContain('"/api/config/export"')
    expect(server).toContain('private static JSONObject removeConfigPack(')
    expect(server).toContain('private static JSONObject exportConfigJson(')
    expect(server).toContain('private static void copyConfigTables(')
  })
})

describe('多包追加：运行时隔离', () => {
  const server = readRepo('server/host/src/shared/ApiServer.java')
  const jars = readRepo('server/host/src/shared/core/Jars.java')
  const siteCtx = readRepo('server/host/src/shared/core/SiteCtx.java')

  it('Jars 按包建 loader，站点按 _pack/站点 jar 定位', () => {
    expect(jars).toContain('mountAllPacks()')
    expect(jars).toContain('SITE_LOADERS.put(cls, loader)')
    expect(jars).toContain('PACK_MAIN.get(pack)')
    expect(jars).toContain('class SiteJarLoader extends URLClassLoader')
    expect(jars).toContain('loadForSite(String site, String fqcn)')
  })

  it('取类/取表按站点，不再全局先命中', () => {
    expect(server).toContain('core.Jars.loadForSite(k, "com.github.catvod.spider." + k)')
    expect(server).toContain('loadClassForSite(site, "com.github.catvod.parser.Json" + e.url)')
    expect(server).toContain('private static JSONArray tableForSite(String site, String name)')
    expect(server).toContain('tableForSite(core.SiteCtx.site(), "rules")')
    expect(siteCtx).toContain('ThreadLocal<String> PACK')
  })

  it('解析/分片代理带上 site，Proxy 多包依次尝试', () => {
    expect(server).toContain('String site = req.optString("site"')
    expect(server).toContain('List<ParseEntry> all = loadParses(site)')
    expect(server).toContain('core.SiteCtx.set(site, base.isEmpty() ? "" : SITE_PACK.getOrDefault(base, ""))')
    expect(server).toContain('List<Class<?>> proxies = new ArrayList<>(core.Jars.proxyClasses())')
    expect(jars).toContain('public static List<Class<?>> proxyClasses()')
  })
})

describe('多包追加：UI 与顺序', () => {
  const view = read('src/views/SettingsView.vue')
  const store = read('src/stores/app.ts')
  const header = read('src/components/layout/AppHeader.vue')
  const api = read('src/api/index.ts')

  it('并入不再因顶层 jar 不同而禁用，并说明新站用自己的程序包/表', () => {
    expect(view).toContain('const mergeBlocked = computed(')
    expect(view).toContain('新站会使用它自己的程序包和表')
    expect(view).toContain('cfgPreview.packJvmOnly')
    expect(view).not.toContain("if (importMode.value === 'merge' && mergeBlocked.value)")
  })

  it('豆瓣固定第一，追加包按 packOrder 分组', () => {
    expect(store).toContain("if (a.key === 'Douban' && b.key !== 'Douban') return -1")
    expect(store).toContain('const ap = a.packOrder ?? 0')
    expect(header).toContain('const siteGroups = computed(')
    expect(header).toContain('v-for="g in siteGroups"')
  })

  it('解析/代理请求带 site，后端按包取表', () => {
    expect(api).toContain('body: { url, flag, name, site }')
    expect(api).toContain("if (opts?.site) params.set('site', opts.site)")
  })

  it('设置页有源包清单、卸载与导出单包', () => {
    expect(view).toContain('fetchConfigPacks')
    expect(view).toContain('removeConfigPack')
    expect(view).toContain('导出范围')
    expect(view).toContain('完整多包只有猫窝自家端能按包取表')
  })
})

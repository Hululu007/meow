import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

/**
 * P0 方言兼容层（2026-12-10）。
 *
 * 背景：Fongmi 的 jar/配置是 CatVod ABI，但它的 QuickJS 脚本沿 vbox 短名
 * （home/category/detail/search/play）+ `getProxy`。喵窝 worker/QuickJS 按
 * CatVod `*Content` 分派，直接导入会「首页有分类、其余全空」。
 *
 * 这里锁两端都做了同一套归一化，避免 PC/Docker 能跑、TV 不能跑。
 */
const ROOT = join(__dirname, '..', '..', '..', '..')
const HOST = readFileSync(join(ROOT, 'server', 'drpy', 'host.js'), 'utf8')
/*
 * 归一/别名/全局的唯一真源：两端都消费这一份（2026-12-10 P0 收口）。
 * 断言必须落在 compat.js 上，否则 Java/JS 里删了重复实现就会被误判为回归。
 */
const COMPAT = readFileSync(join(ROOT, 'server', 'drpy', 'lib', 'compat.js'), 'utf8')
const TV = readFileSync(
  join(
    ROOT,
    'client',
    'apps',
    'tv',
    'app',
    'src',
    'main',
    'java',
    'com',
    'meow',
    'tv',
    'js',
    'QuickJsSpider.java',
  ),
  'utf8',
)
const JS_RT = readFileSync(
  join(
    ROOT,
    'client',
    'apps',
    'tv',
    'app',
    'src',
    'main',
    'java',
    'com',
    'meow',
    'tv',
    'js',
    'QuickJsRuntimeServer.java',
  ),
  'utf8',
)

describe('P0 vbox/Fongmi 短名兼容', () => {
  it('drpy Node：短名归一 + getProxy 别名', () => {
    // 实现收在 compat.js；host.js 只 require 并调用（两端同一份）
    expect(COMPAT).toContain('function normalizeSpider')
    expect(COMPAT).toContain('g.getProxy')
    expect(HOST).toContain('compat.normalizeSpider')
    expect(HOST).toContain('exported = normalizeSpider(exported)')
    // 五种 *Content 别名都要有，缺一个就有一类动作永远空
    for (const fn of ['homeContent', 'categoryContent', 'detailContent', 'searchContent', 'playerContent']) {
      expect(COMPAT).toContain(`out.${fn} =`)
    }
  })

  it('TV QuickJS：同一套归一 + ESM/assets 预处理 + code 字段', () => {
    // Java 里不再有第二份 NORMALIZE_JS：eval assets 里的 compat.js 并调用它
    expect(TV).toContain('__meowCompat.normalizeSpider')
    expect(TV).toContain('preprocessSource')
    expect(TV).toContain('module.exports')
    expect(COMPAT).toContain('g.getProxy')
    expect(TV).toContain('out.put("code", resp.code())')
    // 首屏 home 与 homeVod 的合并在 compat.js，不能只在一端实现
    expect(COMPAT).toContain('out.homeContent = function (filter)')
  })

  it('TV 按需注入 CryptoJS（assets 里的 crypto-js）', () => {
    expect(JS_RT).toContain('public static String assetText(String path)')
    expect(JS_RT).toContain('appCtx')
    expect(TV).toContain('QuickJsRuntimeServer.assetText("js/lib/crypto-js.js")')
    expect(TV).toContain('needCrypto')
    const crypto = readFileSync(
      join(ROOT, 'client', 'apps', 'tv', 'app', 'src', 'main', 'assets', 'js', 'lib', 'crypto-js.js'),
      'utf8',
    )
    expect(crypto.length).toBeGreaterThan(100_000)
    expect(crypto).toContain('CryptoJS')
  })
})

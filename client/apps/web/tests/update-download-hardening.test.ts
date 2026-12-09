import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

/**
 * 在线更新 / 下载加固（2026-12-09 用户点单 1~6）。
 *
 * 六条各锁一处，少一条就退回旧行为：
 *   1. TV 成功线路记忆：原生回传 used 下标，JS 写 meow.accel.best
 *   2. TV 候选短超时探测：黑洞候选不再吃满 15s+30s
 *   3. 载荷检查走 netJob（不再同步冻 JS 线程）
 *   4. 发布清单输出 min_sdk / min_app_version
 *   5. 检查结果持久化（重启不再一律「未检查」）
 *   6. fpkUpgrade 注释与实际判据一致
 */
const ROOT = join(__dirname, '..', '..', '..', '..')
const read = (...p: string[]) => readFileSync(join(ROOT, ...p), 'utf8')

const UPDATER = read(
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
  'AppUpdater.java',
)
const APP_UPDATE = read('client', 'apps', 'web', 'src', 'api', 'appUpdate.ts')
const SETTINGS = read('client', 'apps', 'web', 'src', 'views', 'SettingsView.vue')
const STORE = read('client', 'apps', 'web', 'src', 'stores', 'updateCenter.ts')
const SYNC = read('deploy', 'scripts', 'sync-packages.ps1')
const FPK = read('client', 'apps', 'web', 'src', 'api', 'fpkUpgrade.ts')

describe('① TV 成功线路记忆', () => {
  it('原生回传命中的候选下标', () => {
    expect(UPDATER).toContain('static volatile int usedIndex = -1')
    expect(UPDATER).toContain('usedIndex = i;')
    expect(UPDATER).toContain('",\\"used\\":" + usedIndex')
    expect(UPDATER).toContain('usedIndex = -1;')
  })

  it('JS 按 used 反查候选并写入成功记忆', () => {
    expect(APP_UPDATE).toContain('export function downloadCandidateObjects')
    expect(APP_UPDATE).toContain('export function setDownloadCandidates')
    expect(APP_UPDATE).toContain('export function candidatePipe')
    expect(APP_UPDATE).toContain('export function noteDownloadState')
    expect(APP_UPDATE).toContain("rememberAccelWinner('file', cands[used])")
    expect(APP_UPDATE).toContain('markAccelResult(cands[i], false)')
    // 轮询入口（readProgress）必须调，否则所有调用方都得各写一遍
    expect(APP_UPDATE).toContain('noteDownloadState({ state: j.state, used: j.used })')
    // 三个下载调用点都要留住候选对象
    expect(SETTINGS).toContain('setDownloadCandidates(assetCands)')
    expect(SETTINGS).toContain('candidatePipe(assetCands)')
    expect(SETTINGS).toContain('noteDownloadState({ state: st.state, used: st.used })')
  })
})

describe('② TV 候选短超时探测', () => {
  it('探测客户端 5s/6s，先探测再真下载', () => {
    expect(UPDATER).toContain('private static OkHttpClient probeHttp()')
    expect(UPDATER).toContain('.connectTimeout(5, java.util.concurrent.TimeUnit.SECONDS)')
    expect(UPDATER).toContain('.readTimeout(6, java.util.concurrent.TimeUnit.SECONDS)')
    expect(UPDATER).toContain('String probeErr = probe(fUrls[i].trim(), fToken);')
    expect(UPDATER).toContain('continue;')
  })
})

describe('③ 载荷检查不再同步冻线程', () => {
  it('payloadInstall 走 bridgeManifestCheck（netJob），没有同步 checkOne 循环', () => {
    const at = SETTINGS.indexOf('async function payloadInstall()')
    expect(at).toBeGreaterThan(-1)
    const body = SETTINGS.slice(at, at + 2600)
    expect(body).toContain('bridgeManifestCheck(')
    expect(body).toContain("pipe: 'payloadCheckCandidates'")
    expect(body).toContain("fromText: 'payloadCheckFromText'")
    // 旧的同步循环（const checkOne + for downloadCandidates(src)）必须消失
    expect(body).not.toContain('const checkOne = (u: string)')
    expect(body).not.toContain('for (const c of downloadCandidates(src))')
    expect(body).toContain('b.payloadDownloadCandidates(src, tok, candidatePipe(assetCands))')
  })

  it('原生下载不再二次同步拉清单（复用 netJob 写下的缓存）', () => {
    const bridge = read(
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
      'TvBridge.java',
    )
    // payloadCheckFromText 必须把原文写进 moduleCatalogJson
    const at = bridge.indexOf('public String payloadCheckFromText')
    expect(at).toBeGreaterThan(-1)
    expect(bridge.slice(at, at + 700)).toContain('moduleCatalogJson = text;')
    // payloadDownloadCandidates 只在缓存为空时才同步检查
    const dl = bridge.indexOf('public String payloadDownloadCandidates')
    expect(dl).toBeGreaterThan(-1)
    const body = bridge.slice(dl, dl + 1400)
    expect(body).toContain('moduleCatalogJson.contains("\\"packages\\"")')
    expect(body).toContain('if (chk.contains("\\"ok\\":false")) return chk;')
  })
})

describe('④ 发布清单输出安装门槛', () => {
  it('Render-ManifestText 渲染 min_sdk / min_app_version', () => {
    const at = SYNC.indexOf('function Render-ManifestText')
    expect(at).toBeGreaterThan(-1)
    const body = SYNC.slice(at, at + 2600)
    expect(body).toContain('"min_sdk')
    expect(body).toContain('"min_app_version')
    expect(body).toContain('[int]$p.min_sdk')
    expect(body).toContain('[string]$p.min_app_version')
  })
})

describe('⑤ 检查结果持久化', () => {
  it('存结果 + 冷启动水合 + 卸载时清掉可更新', () => {
    expect(STORE).toContain("const RESULT_KEY = 'meow.update.lastResult'")
    expect(STORE).toContain('function saveResults(kind: UpdateKind)')
    expect(STORE).toContain('function initResults()')
    expect(STORE).toContain('initResults()')
    expect(STORE).toContain('saveResults(kind)')
    expect(STORE).toContain('RESULT_TTL_MS')
    // 有新鲜时间戳就算「查过了」，即使 latest 为 null（已是最新的结论也要恢复）
    expect(STORE).toContain("if (fresh('module')) {")
    expect(STORE).toContain("if (fresh('payload')) {")
    // 水合出来的「可更新」在模块已卸载时必须清掉
    expect(STORE).toContain('moduleLatest.value = null')
    expect(STORE).toContain('pythonLatest.value = null')
    expect(STORE).toContain('payloadLatest.value = null')
  })
})

describe('⑥ 注释与实际判据一致', () => {
  it('不再写「TV 用 5s×200KB」', () => {
    expect(FPK).not.toContain('5s×200KB')
    expect(FPK).toContain('TV 原生 AppUpdater')
    expect(FPK).toContain('32KB/s × 8s')
  })
})

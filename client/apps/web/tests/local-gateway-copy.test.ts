import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { backendErrorText } from '@/utils/backendError'

/**
 * 本机执行「缺源包」文案（2026-11-30 用户口径）。
 *
 * 旧文案是「内置 jar 落地失败」：公开壳本来就不带源包，这句话既像 BUG、
 * 又不可行动，实机排查时还把「adb reverse 占端口」误认成 jar 问题。
 * 现在统一说「源包未导入，请先导入源包」。
 */
const ROOT = join(__dirname, '..', '..', '..', '..')
const read = (...p: string[]) => readFileSync(join(ROOT, ...p), 'utf8')

describe('本机执行缺源包文案', () => {
  it('原生错误里不再出现「内置 jar 落地失败」黑话', () => {
    const bridge = read('client', 'apps', 'tv', 'app', 'src', 'main', 'java', 'com', 'meow', 'tv', 'TvBridge.java')
    expect(bridge).not.toContain('内置 jar 落地失败')
    expect(bridge).toContain('未导入源包，本机执行不可用')
  })

  it('spider 失败原因用「源包」措辞，且换配置会清掉旧文案', () => {
    const host = read('client', 'apps', 'tv', 'app', 'src', 'main', 'java', 'com', 'meow', 'tv', 'LocalSpiderHost.java')
    expect(host).toContain('源包下载失败：')
    expect(host).toContain('源包暂时不可用（约 2 分钟后自动重试）')
    expect(host).not.toContain('jar 近期下载失败')
    // clear() 里的复位（旧文案不能被当成这次的结果展示）
    const at = host.indexOf('static synchronized void clear')
    expect(host.slice(at, at + 800)).toContain('lastError = ""')
  })

  it('设置页启用失败的文案是可行动的', () => {
    const settings = read('client', 'apps', 'web', 'src', 'views', 'SettingsView.vue')
    expect(settings).toContain('源包未导入，本机执行不可用；请先导入源包')
    // 只查回退值本身（注释里引用旧文案做历史说明，不算用户可见）
    expect(settings).not.toContain("jarMsg = p ? '' : '（内置 jar")
  })

  it('离线卡把原生原因展示出来，不吞掉', () => {
    const s = backendErrorText({
      provider: 'none',
      shell: 'tv',
      base: '',
      nativeMessage: '未导入源包，本机执行不可用；请先导入源包',
    })
    expect(s).toContain('未导入源包')
    expect(s).not.toContain('jar')
  })
})

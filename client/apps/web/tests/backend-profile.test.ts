import { describe, expect, it } from 'vitest'
import {
  isTvLocalGatewayUrl,
  resolveBackendProvider,
  TV_GATEWAY_BASE,
} from '../src/utils/backendProfile'

/**
 * 后端形态判定（2026-11-30）。
 *
 * 同一句「连不上」在六种环境里修法不同：Docker 只能等服务重启、PC 插件要
 * 去插件页、TV 本机网关可以原生拉活、iOS 端内后端只能等 JVM、远端只能改地址。
 * provider 判错 → 卡片按钮指错路。
 */
describe('resolveBackendProvider', () => {
  it('浏览器 / Docker 同源', () => {
    expect(resolveBackendProvider({ shell: 'web', base: '' })).toBe('same-origin')
    expect(resolveBackendProvider({ shell: 'fpk', base: '' })).toBe('same-origin')
    expect(resolveBackendProvider({ shell: 'web', base: 'http://192.168.1.5:30011' })).toBe(
      'remote',
    )
  })

  it('TV：本机网关 / paused / 远端 / 无地址', () => {
    expect(
      resolveBackendProvider({ shell: 'tv', base: TV_GATEWAY_BASE, tvMode: 'local' }),
    ).toBe('tv-local')
    // 停用后地址还在：仍按 tv-local，卡片才能显示「已停用 + 启用」
    expect(
      resolveBackendProvider({ shell: 'tv', base: TV_GATEWAY_BASE, tvMode: 'paused' }),
    ).toBe('tv-local')
    expect(
      resolveBackendProvider({ shell: 'tv', base: 'http://192.168.1.10:30011', tvMode: 'remote' }),
    ).toBe('remote')
    expect(resolveBackendProvider({ shell: 'tv', base: '', tvMode: '' })).toBe('none')
    // 手填到本机其它端口：不是端内网关，不能触发原生拉活
    expect(
      resolveBackendProvider({ shell: 'tv', base: 'http://127.0.0.1:30011', tvMode: '' }),
    ).toBe('remote')
  })

  it('iOS：端内 JVM / 外部覆盖 / 桥没给地址', () => {
    expect(resolveBackendProvider({ shell: 'ios', base: '', iosBase: TV_GATEWAY_BASE })).toBe(
      'ios-embedded',
    )
    expect(
      resolveBackendProvider({ shell: 'ios', base: '', iosBase: 'https://nas.example.com' }),
    ).toBe('remote')
    expect(resolveBackendProvider({ shell: 'ios', base: '', iosBase: '' })).toBe('none')
  })

  it('PC：插件托管 / 手填远端 / 回环端口顺延', () => {
    expect(
      resolveBackendProvider({ shell: 'tauri', base: '', pluginBase: 'http://127.0.0.1:9980' }),
    ).toBe('desktop-plugin')
    expect(
      resolveBackendProvider({
        shell: 'tauri',
        base: 'http://192.168.1.5:30011',
        pluginBase: 'http://127.0.0.1:9980',
        manual: 'http://192.168.1.5:30011',
      }),
    ).toBe('remote')
    // 9979 被占、插件顺延到 9980：provider 跟插件走（与 resolveBase 一致）
    expect(
      resolveBackendProvider({
        shell: 'tauri',
        base: 'http://127.0.0.1:9980',
        pluginBase: 'http://127.0.0.1:9980',
        manual: 'http://127.0.0.1:9979',
      }),
    ).toBe('desktop-plugin')
  })
})

describe('isTvLocalGatewayUrl', () => {
  it('只认 loopback + 9978', () => {
    expect(isTvLocalGatewayUrl('http://127.0.0.1:9978')).toBe(true)
    expect(isTvLocalGatewayUrl('http://localhost:9978/')).toBe(true)
    expect(isTvLocalGatewayUrl('http://127.0.0.1:30011')).toBe(false)
    expect(isTvLocalGatewayUrl('http://192.168.1.10:9978')).toBe(false)
    expect(isTvLocalGatewayUrl('')).toBe(false)
  })
})

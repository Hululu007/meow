import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import {
  backoffDelay,
  BOOTSTRAP_BACKOFF,
  ENSURE_BACKOFF,
  readTvState,
} from '../src/composables/useBackendRecovery'

describe('恢复退避', () => {
  it('按表取值，超出后用最后一档（不能无限重试更密）', () => {
    expect(backoffDelay(BOOTSTRAP_BACKOFF, 0)).toBe(0)
    expect(backoffDelay(BOOTSTRAP_BACKOFF, 1)).toBe(3000)
    expect(backoffDelay(BOOTSTRAP_BACKOFF, 4)).toBe(60000)
    expect(backoffDelay(BOOTSTRAP_BACKOFF, 99)).toBe(60000)
    expect(backoffDelay(ENSURE_BACKOFF, 3)).toBe(20000)
    expect(backoffDelay([], 0)).toBe(0)
  })
})

describe('readTvState', () => {
  it('解析原生 connState 的恢复字段', () => {
    const fake = {
      connState: () =>
        JSON.stringify({
          mode: 'paused',
          gatewayRunning: false,
          starting: false,
          retryCount: 2,
          lastError: 'boom',
          bootstrapMessage: '已停用',
          gateway: '',
        })
    }
    expect(readTvState(fake)).toEqual({
      mode: 'paused',
      gatewayRunning: false,
      starting: false,
      retryCount: 2,
      lastError: 'boom',
      bootstrapMessage: '已停用',
      gateway: '',
    })
  })

  it('坏 JSON / 缺方法返回 null，不抛', () => {
    expect(readTvState({ connState: () => 'not-json' })).toBeNull()
    expect(readTvState({})).toBeNull()
    expect(readTvState(null)).toBeNull()
  })

  it('mode 只接受三个已知值', () => {
    const fake = { connState: () => JSON.stringify({ mode: 'weird' }) }
    expect(readTvState(fake)?.mode).toBe('')
  })
})

describe('调度器不越权', () => {
  const src = readFileSync(
    join(__dirname, '..', 'src', 'composables', 'useBackendRecovery.ts'),
    'utf8',
  )

  it('paused 不自动拉活', () => {
    expect(src).toContain("if (store.mode === 'paused') return 'blocked'")
    expect(src).toContain("if (store.mode === 'paused') {\n      store.markOffline()")
  })

  it('TV 远端绝不自动切回本机网关', () => {
    // ensureGateway 只处理 tv-local；remote/same-origin/ios 只 probe
    expect(src).toContain("if (store.provider !== 'tv-local') return")
    expect(src).toContain('await probeBackend()')
  })

  it('PC 插件只刷新地址与安装态，不自动 start/stop', () => {
    expect(src).toContain('refreshDesktopBase()')
    expect(src).toContain('refreshPluginInstalled()')
    expect(src).not.toContain('startPlugin(')
    expect(src).not.toContain('stopPlugin(')
  })

  it('在线也要低频探活：本机 5s / 远端 30s，net-unhealthy 立刻探', () => {
    expect(src).toContain('ONLINE_PROBE_MS')
    expect(src).toContain("provider === 'tv-local' ? RECOVERY_TICK_MS : ONLINE_PROBE_MS")
    expect(src).toContain("'meow:net-unhealthy'")
  })

  it('iOS 端内没有 JS 重启入口：none 分支只 markOffline', () => {
    const none = src.slice(src.indexOf("if (provider === 'none')"), src.indexOf("if (provider === 'tv-local')"))
    expect(none).toContain('store.markOffline()')
    expect(none).not.toContain('startLocalGateway')
  })
})

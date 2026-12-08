import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

/**
 * iOS 回前台：端内 JVM 重启窗口不能甩「Load failed」错误页（2026-12-08 实报）。
 *
 * 判定必须放在"换线路"之前：后端不可达时换哪条线都一样失败，
 * 还会把整部片的线路全部标死；恢复后用户只能重进页面。
 */
const ROOT = join(__dirname, '..', '..', '..', '..')
const play = readFileSync(join(ROOT, 'client/apps/web', 'src', 'views', 'PlayView.vue'), 'utf8')

describe('iOS 后端重启提示', () => {
  it('网络级失败先探活后端，不可达进「后端重启中」而不是错误页', () => {
    expect(play).toContain('enterBackendRestartIfNeeded')
    expect(play).toContain('probeBackend(1500)')
    expect(play).toContain('backendRestarting.value = true')
    expect(play).toContain('后端正在重启')
    // 必须排在 addFailedLine / 自动换线之前
    const catchAt = play.indexOf('} catch (e: any) {')
    const guardAt = play.indexOf('enterBackendRestartIfNeeded(msg)', catchAt)
    const addFailAt = play.indexOf('addFailedLine(flag.value, 1, `取址失败', catchAt)
    expect(guardAt).toBeGreaterThan(catchAt)
    expect(addFailAt).toBeGreaterThan(guardAt)
  })

  it('探活恢复后自动重跑取址；60 秒仍不可达才退回普通错误', () => {
    expect(play).toContain('void load()')
    expect(play).toContain('60_000')
    expect(play).toContain('stopBackendRestartWatch')
    expect(play).toContain('后端长时间未恢复')
  })
})

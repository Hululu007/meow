import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { FPK_APP_CANDIDATES, pickInstalledApp } from '../src/api/fpkUpgrade'

/**
 * OECT fpk 在线更新在 1% 中止（2026-12-05）：
 * 文案「读不到应用所在的存储卷，为避免装错分区已中止」。
 *
 * 真因：改名后**应用中心里的安装名是 meowtv**，而客户端一直拿 'meow' 去
 * `app/installed` 精确匹配 → installed=null → 卷号守卫直接中止。
 * 而真机上 `app/detail?appName=meowtv` 是能给出 `installVolumeID=2,
 * installType=volume` 的（本次 SSH 实测）。
 */
const REPO = join(__dirname, '..', '..', '..', '..')

/** 飞牛 `app/installed` 的真机形状（节选自 OECT 1.4.0 返回） */
const OECT_LIST = {
  code: 0,
  data: {
    list: [
      { appName: 'trim.photos', version: '1.2.5' },
      { appName: 'meowtv', version: '1.4.0', installVolumeID: 2, installType: 'volume' },
    ],
  },
}

describe('fpk 应用名：索引键与应用中心安装名是两回事', () => {
  it('新版安装名 meowtv 能被识别（OECT 失败真因）', () => {
    const app = pickInstalledApp(OECT_LIST)
    expect(app).not.toBeNull()
    expect(app?.name).toBe('meowtv')
    expect(app?.version).toBe('1.4.0')
    expect(app?.volumeID).toBe(2)
    expect(app?.installType).toBe('volume')
  })

  it('旧版安装名 meow 仍兼容', () => {
    const app = pickInstalledApp({ items: [{ appName: 'meow', version: '1.2.0' }] })
    expect(app?.name).toBe('meow')
  })

  it('两个候选同时存在时优先 meowtv（改名后的正式名）', () => {
    const app = pickInstalledApp([
      { appName: 'meow', version: '1.3.0' },
      { appName: 'meowtv', version: '1.4.0' },
    ])
    expect(app?.name).toBe('meowtv')
  })

  it('列表里没有本应用 → null（不能把别的应用当自己）', () => {
    expect(pickInstalledApp({ list: [{ appName: 'trim.photos' }] })).toBeNull()
    expect(pickInstalledApp(null)).toBeNull()
  })

  it('候选常量保持 meowtv 优先', () => {
    expect(FPK_APP_CANDIDATES[0]).toBe('meowtv')
    expect(FPK_APP_CANDIDATES).toContain('meow')
  })
})

describe('fpk 更新：名字用错的地方全部收口（源码契约）', () => {
  const src = readFileSync(join(REPO, 'client', 'apps', 'web', 'src', 'api', 'fpkUpgrade.ts'), 'utf8')

  it('app/detail 用实际安装名查询，不再拿索引键 meow 去查', () => {
    expect(src).toContain('/api/_shell/app/detail?app=${encodeURIComponent(app.name)}')
    expect(src).not.toContain('/api/_shell/app/detail?app=${FPK_APP_NAME}')
  })

  it('update/task 的 appName 用实际安装名（meowtv / meow），不是索引键', () => {
    expect(src).toContain('const centerAppName = installed?.name || FPK_APP_CANDIDATES[0]')
    expect(src).toContain('appName: centerAppName')
    expect(src).not.toContain('appName: FPK_APP_NAME')
  })

  it('索引键与资产前缀仍是 meow（协议键，不能跟着应用名改）', () => {
    expect(src).toContain('export const FPK_APP_NAME = \'meow\'')
  })
})

describe('导入卡片：写入提示在「写入中…」按钮上方（2026-12-05 用户要求）', () => {
  const view = readFileSync(
    join(REPO, 'client', 'apps', 'web', 'src', 'views', 'SettingsView.vue'),
    'utf8',
  )

  it('cfgMsg 只出现一次，且顺序在写入按钮之前', () => {
    const msgAt = view.indexOf('v-if="cfgMsg"')
    const btnAt = view.indexOf("cfgBusy ? '写入中…'")
    expect(msgAt).toBeGreaterThan(-1)
    expect(btnAt).toBeGreaterThan(-1)
    expect(msgAt).toBeLessThan(btnAt)
    // 不再残留卡片下方那份（曾出现两处）
    expect(view.split('v-if="cfgMsg"').length - 1).toBe(1)
  })
})

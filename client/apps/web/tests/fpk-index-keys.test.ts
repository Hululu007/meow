import { describe, expect, it } from 'vitest'
import {
  FPK_INDEX_KEYS,
  fpkAppEntry,
  pickLatest,
  type FpkIndex,
  type FpkShellInfo,
} from '../src/api/fpkUpgrade'

/**
 * FnDepot 索引键对齐（2026-12-08）
 *
 * 商店按「索引键 == 应用中心 appName」判断已安装/可更新。1.4.0 起 fpk manifest
 * 的 appname 改成了 `meowtv`，但 FnDepot 索引键还是 `meow` → 商店把已安装的
 * meowtv 当成未安装，显示「安装」并走 install 接口，被应用中心以
 * 「10236 应用已安装」拒绝（OECT 实测）。
 *
 * 主仓 `fpk-updates` 仍是 `apps.meow`（旧客户端协议键，不能改），所以客户端
 * 必须两种键都能读：新 FnDepot 索引命中 meowtv，旧索引 / 主仓镜像回落 meow。
 */
function idx(apps: FpkIndex['apps']): FpkIndex {
  return { url: 'https://example.test/fnpack.json', apps }
}

const pkg = (v: string) => ({
  download_url: `https://example.test/MeowTV_01_fnos_arm_${v}.fpk`,
  sha256: 'a'.repeat(64),
  size: 1,
})

describe('fpk 索引键：meowtv / meow 双兼容', () => {
  it('新 FnDepot 索引（meowtv）能命中', () => {
    const i = idx({ meowtv: { releases: { '1.5.6': { packages: { arm: pkg('1.5.6') } } } } })
    expect(fpkAppEntry(i)?.releases?.['1.5.6']).toBeTruthy()
  })

  it('主仓镜像 / 旧索引（meow）仍能命中', () => {
    const i = idx({ meow: { releases: { '1.5.6': { packages: { arm: pkg('1.5.6') } } } } })
    expect(fpkAppEntry(i)?.releases?.['1.5.6']).toBeTruthy()
  })

  it('两个键同时存在时 meowtv 优先（迁移期不读旧条目）', () => {
    const i = idx({
      meow: { releases: { '1.5.5': { packages: { arm: pkg('1.5.5') } } } },
      meowtv: { releases: { '1.5.6': { packages: { arm: pkg('1.5.6') } } } },
    })
    expect(Object.keys(fpkAppEntry(i)?.releases || {})).toEqual(['1.5.6'])
  })

  it('pickLatest 能从 meowtv 索引里挑出新版本', () => {
    const i = idx({ meowtv: { releases: { '1.5.6': { packages: { arm: pkg('1.5.6') } } } } })
    const got = pickLatest(i, { arch: 'aarch64' } as unknown as FpkShellInfo, '1.5.3')
    expect(got && 'latest' in got ? got.latest.version : null).toBe('1.5.6')
  })

  it('候选顺序保持 meowtv 在前', () => {
    expect(FPK_INDEX_KEYS[0]).toBe('meowtv')
  })
})

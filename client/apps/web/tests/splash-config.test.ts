/**
 * 品牌开屏门禁（2026-11-12）。
 *
 * 三处视觉必须一致，否则会出现「系统开屏一张脸 → 闪黑 → 应用」：
 *  ① Android 12+ 系统开屏：values-v31 的 Theme.MeowSplash；
 *  ② 所有版本的 SplashActivity（品牌图 + 应用名 + 正在启动）；
 *  ③ PC 的 sidecar 启动遮罩（图标 + 应用名 + 正在启动后端）。
 *
 * 注：曾试过"开屏与 WebView 同层、首屏数据就绪再撤"的预加载方案，评估后
 * 放弃——品牌窗口底色已经覆盖加载过程，预加载只省约 300ms，却要在关键
 * 启动路径上引入桥接信号/注入后 reload 的时序和兜底。
 */
import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

const ROOT = join(__dirname, '..', '..', '..', '..')
const tv = (...p: string[]) => readFileSync(join(ROOT, 'client', 'apps', 'tv', ...p), 'utf8')
const web = (...p: string[]) => readFileSync(join(ROOT, 'client', 'apps', 'web', ...p), 'utf8')

describe('Android 开屏', () => {
  const manifest = tv('app', 'src', 'main', 'AndroidManifest.xml')

  it('桌面入口在 SplashActivity（LAUNCHER + LEANBACK），MainActivity 不再抢入口', () => {
    const splash = manifest.slice(manifest.indexOf('.SplashActivity'))
    const block = splash.slice(0, splash.indexOf('</activity>'))
    expect(block).toContain('android.intent.action.MAIN')
    expect(block).toContain('android.intent.category.LAUNCHER')
    expect(block).toContain('android.intent.category.LEANBACK_LAUNCHER')

    const main = manifest.slice(manifest.indexOf('.MainActivity'))
    const mainBlock = main.slice(0, main.indexOf('/>') + 2)
    expect(mainBlock).not.toContain('android.intent.action.MAIN')
    // 调试/安装器仍要能显式拉起
    expect(mainBlock).toContain('android:exported="true"')
  })

  it('主题：主界面与开屏用品牌底，播放/配置仍纯黑', () => {
    const themes = tv('app', 'src', 'main', 'res', 'values', 'themes.xml')
    expect(themes).toContain('name="Theme.MeowSplash"')
    expect(themes).toContain('name="Theme.MeowMain"')
    expect(themes).toContain('@drawable/splash_window_bg')
    // 其它 Activity 的主题不能带 logo，否则打开播放器会闪一下
    expect(manifest).toMatch(/\.MainActivity[\s\S]{0,400}android:theme="@style\/Theme\.MeowMain"/)
    expect(manifest).toMatch(/\.NativePlayerActivity[\s\S]{0,400}android:theme="@style\/Theme\.MeowTv"/)
  })

  it('Android 12+ 系统开屏：底色 + 图标 + 时长', () => {
    const v31 = tv('app', 'src', 'main', 'res', 'values-v31', 'themes.xml')
    expect(v31).toContain('android:windowSplashScreenBackground')
    expect(v31).toContain('android:windowSplashScreenAnimatedIcon')
    expect(v31).toContain('android:windowSplashScreenAnimationDuration')
    expect(v31).toContain('@color/brand_splash_bg')
  })

  it('SplashActivity 真的会跳到 MainActivity，且最短展示不是 0', () => {
    const act = tv('app', 'src', 'main', 'java', 'com', 'meow', 'tv', 'SplashActivity.java')
    expect(act).toContain('new Intent(SplashActivity.this, MainActivity.class)')
    expect(act).toContain('MIN_SHOW_MS')
    expect(act).toContain('猫窝')
  })
})

describe('PC 启动遮罩', () => {
  const main = web('src', 'main.ts')
  const mask = web('src', 'utils', 'bootMask.ts')

  it('PC 走 bootMask 品牌层（背景图 + 白猫 + 应用名 + 状态行）', () => {
    expect(main).toContain('bootMask.showBrand')
    expect(main).toContain('正在启动后端…')
    expect(main).toContain('bootMask.update(msg)')
    expect(mask).toContain('splash-cat.png')
    expect(mask).toContain('splash-bg.jpg')
    expect(mask).toContain("textContent = '猫窝'")
  })

  it('Web/iOS 首屏也用品牌层，TV 不重复（原生三层已覆盖）', () => {
    expect(main).toContain("currentShell() !== 'tv'")
    expect(main).toContain('bootMask.readyBrand()')
    expect(mask).toContain("currentShell() === 'tv'")
  })

  it('不引入开屏预加载桥（启动路径保持简单）', () => {
    expect(main).not.toContain('pageReady')
    expect(main).not.toContain('meow:home-ready')
  })
})

/**
 * 开屏背景按方向取图（2026-12-07）。
 *
 * Android 按资源限定符自动选 drawable-land-nodpi / drawable-port-nodpi，
 * 这里锁的是「别把横竖两张图放反、别删掉默认兜底」——放反了系统照样能跑，
 * 但横屏电视上会拿竖图裁切，只有肉眼能看出来。
 */
describe('开屏背景按方向取图', () => {
  const res = (...p: string[]) =>
    join(ROOT, 'client', 'apps', 'tv', 'app', 'src', 'main', 'res', ...p)

  // 读 JPEG SOF 段拿宽高：只依赖文件字节，不引第三方库
  function jpegSize(path: string): { w: number; h: number } {
    const buf = readFileSync(path)
    let i = 2
    while (i < buf.length) {
      if (buf[i] !== 0xff) { i++; continue }
      const marker = buf[i + 1]
      const len = buf.readUInt16BE(i + 2)
      if (marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4 && marker !== 0xc8 && marker !== 0xcc) {
        return { h: buf.readUInt16BE(i + 5), w: buf.readUInt16BE(i + 7) }
      }
      i += 2 + len
    }
    throw new Error('no SOF marker: ' + path)
  }

  it('land 资源是横图，port 资源是竖图，默认兜底存在', () => {
    const land = jpegSize(res('drawable-land-nodpi', 'splash_bg.jpg'))
    const port = jpegSize(res('drawable-port-nodpi', 'splash_bg.jpg'))
    const fallback = jpegSize(res('drawable-nodpi', 'splash_bg.jpg'))
    expect(land.w).toBeGreaterThan(land.h)
    expect(port.h).toBeGreaterThan(port.w)
    // orientation 只有 land/port 两种，兜底只防解析异常，用横图
    expect(fallback.w).toBeGreaterThan(fallback.h)
  })

  it('SplashActivity 用整屏背景 + 白猫，不再用方形 launcher 图标', () => {
    const act = tv('app', 'src', 'main', 'java', 'com', 'meow', 'tv', 'SplashActivity.java')
    expect(act).toContain('R.drawable.splash_bg')
    expect(act).toContain('R.drawable.splash_cat')
    expect(act).toContain('CENTER_CROP')
    expect(act).not.toContain('R.mipmap.ic_launcher')
  })

  it('窗口底色与系统开屏也用同一张背景/白猫', () => {
    const windowBg = tv('app', 'src', 'main', 'res', 'drawable', 'splash_window_bg.xml')
    expect(windowBg).toContain('@drawable/splash_bg')
    expect(windowBg).toContain('@drawable/splash_cat')
    const v31 = tv('app', 'src', 'main', 'res', 'values-v31', 'themes.xml')
    expect(v31).toContain('@mipmap/ic_splash')
    // 必须是自适应图标：非自适应会被系统垫白底板，白猫直接消失（.77 实测）
    const splashIcon = tv('app', 'src', 'main', 'res', 'mipmap-anydpi-v26', 'ic_splash.xml')
    expect(splashIcon).toContain('<adaptive-icon')
    expect(splashIcon).toContain('@color/brand_splash_bg')
  })
})

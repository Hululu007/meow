import { describe, expect, it } from 'vitest'
import { readFileSync } from 'node:fs'
import { join } from 'node:path'

/**
 * 2026-12-01 用户清单（详情 / 直播 / 设置搜索 / AI 候选）门禁。
 */
const ROOT = join(__dirname, '..', '..', '..', '..')
const read = (...p: string[]) => readFileSync(join(ROOT, ...p), 'utf8')
const detail = read('client', 'apps', 'web', 'src', 'views', 'DetailView.vue')
const live = read('client', 'apps', 'web', 'src', 'views', 'LiveView.vue')
const settings = read('client', 'apps', 'web', 'src', 'views', 'SettingsView.vue')
const ai = read('client', 'apps', 'web', 'src', 'components', 'ai', 'AiPanel.vue')

describe('详情页：去掉快捷集数胶囊 + 长集名自适应', () => {
  it('快捷集数条已整段移除', () => {
    expect(detail).not.toContain('quickEps')
    expect(detail).not.toContain('快捷集数条')
  })

  it('长集名按最长那条自适应列宽（所有端），横屏自动多列、竖屏不溢出', () => {
    expect(detail).toContain('const epLabelMetrics = computed(')
    expect(detail).toContain('minmax(min(100%, ${epLabelMetrics.value.px}px), 1fr)')
    // 短名保持原来的密集网格
    expect(detail).toContain('max-sm:grid-cols-4 sm:grid-cols-5 md:grid-cols-8')
    expect(detail).toContain('ep-label no-scrollbar block overflow-x-auto whitespace-nowrap')
    expect(detail).toContain('@focus="revealEpLabel"')
    expect(detail).toContain('function revealEpLabel(')
    // 长名也保持居中（用户口径 2026-12-01）
    expect(detail).toContain('px-2 py-2 text-center text-[13px]')
    expect(detail).not.toContain("epLongNames ? 'text-left'")
  })
})

describe('直播页：返回位置/动作对齐点播 + TV 横屏不渲染底栏', () => {
  it('底栏判据改成 TV 壳 + 横屏（身份 + 方向）', () => {
    expect(live).toContain('const tvLandscape = computed(() => isTvEnv() && landscape.value)')
    expect(live).toContain('v-if="!showGuide && !tvLandscape"')
    expect(live).toContain('if (tvLandscape.value) return')
  })

  it('左上角返回与点播同款：位置 + 判据 + leaveLive', () => {
    expect(live).toContain('const showLiveBackBtn = computed(')
    expect(live).toContain('showPlayerBackButton(isTvEnv(), pointerSeen.value, isBigScreenLandscape())')
    expect(live).toContain('left-[calc(1rem+env(safe-area-inset-left))]')
    expect(live).toContain('sm:left-[calc(1.25rem+env(safe-area-inset-left))]')
    expect(live).toContain('@click.stop="leaveLive"')
    expect(live).not.toContain('showExitFsButton')
  })
})

describe('设置页搜索：TV 上渲染成按钮（对齐顶栏），OK 弹原生输入', () => {
  it('TV 分支是 button + nativeInputText，Web 仍是真 input', () => {
    expect(settings).toContain('function openSetSearch()')
    expect(settings).toContain("nativeInputText('搜索设置项'")
    expect(settings).toContain('v-if="isTvShell()"')
    expect(settings).toContain('@click="openSetSearch"')
    // 非 TV 保留原来的就地输入
    expect(settings).toContain('v-else')
    expect(settings).toContain('@click="tvInlineInput"')
  })
})

describe('AI 命令候选：限高可滚，不再被面板裁掉', () => {
  it('候选列表有 max-height + overflow-y-auto', () => {
    expect(ai).toContain('max-h-[min(52vh,24rem)]')
    expect(ai).toContain('overflow-y-auto')
    expect(ai).toContain('overscroll-contain')
  })
})

describe('横屏：历史/收藏/片库页签是竖屏专属', () => {
  const tabs = read('client', 'apps', 'web', 'src', 'components', 'common', 'MeTabs.vue')
  const me = read('client', 'apps', 'web', 'src', 'views', 'MeView.vue')
  const lib = read('client', 'apps', 'web', 'src', 'views', 'LibraryView.vue')
  const swipe = read('client', 'apps', 'web', 'src', 'composables', 'useSwipeTabs.ts')

  it('页签栏横屏隐藏（CSS 层收口，所有页面共用）', () => {
    expect(tabs).toContain('landscape:hidden')
  })

  it('左右滑手势同步按方向禁用，不留"页签藏了还能切页"', () => {
    expect(swipe).toContain('enabled?: () => boolean')
    expect(swipe).toContain('if (opts.enabled && !opts.enabled())')
    for (const src of [me, lib]) {
      expect(src).toContain("import { isLandscapeViewport } from '@/compat/deviceForm'")
      expect(src).toContain('enabled: () => !isLandscapeViewport()')
    }
  })
})

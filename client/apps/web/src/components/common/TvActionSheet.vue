<script setup lang="ts">
/**
 * 遥控器「菜单键」弹出的操作面板。
 *
 * 为什么需要：卡片上的「移除 / 详情」是 hover 才出现的浮层按钮，鼠标能点，
 * 遥控器够不到（没有 hover，也没法把焦点停在 opacity:0 的元素上）。
 * 电视通用的做法是给当前选中的卡片挂一个上下文菜单——按菜单键列出
 * 这张卡片能做的事。
 *
 * 数据来源是**页面注册的 provider**，不是一个全局动作表：只有当前页知道
 * 焦点在哪张卡片、能对它做什么。
 */
import { closeTvMenu, tvMenuActions, tvMenuIsOpen, tvMenuTitle } from '@/stores/tvMenu'
import { nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'

const panel = ref<HTMLElement>()

/**
 * 返回键要能关掉这个面板（2026-11-04 审计补）。
 *
 * App.vue 的返回键只会把 Escape 派发给可见的 `[data-tv-scope]` / `[role=dialog]`，
 * 然后无条件 return true —— 本组件原来是**唯一一个没有 Escape 接收端**的
 * 全局弹层，于是面板开着时按返回：面板不关、按键还被吞掉，用户只能再按
 * 菜单键或选一个动作才能退出。
 */
function onEscape(e: KeyboardEvent) {
  if (e.key !== 'Escape') return
  if (tvMenuIsOpen()) closeTvMenu()
}

onMounted(() => document.addEventListener('keydown', onEscape))
onBeforeUnmount(() => document.removeEventListener('keydown', onEscape))

let closeGen = 0
watch(tvMenuIsOpen, async (v) => {
  if (!v) return
  closeGen++
  // 重开前清掉上一次拖拽的残留（甩出关掉时内联样式还挂在面板上）
  const el = panel.value
  if (el) {
    el.style.transition = ''
    el.style.transform = ''
  }
  dragY.value = 0
  dragging = false
  suppressClick = false
  // 打开后把焦点交给第一个动作：电视上焦点框不动就等于"没打开"
  await nextTick()
  const first = panel.value?.querySelector('button')
  first?.focus()
})

/*
 * 下滑关闭（2026-12-02，iOS sheet 语义）。
 *
 * <p>只关心**向下**的拖拽：跟手位移（不调 preventDefault，页面照常滚），
 * 松手时「位移够长 OR 甩动速度够快」就滑出屏幕并关闭，否则弹簧回位。
 * 速度阈值 0.35px/ms、距离 96px 与 useSwipeTabs 同一套判据。
 *
 * <p>门禁：只在小屏（底部弹层布局）启用 —— ≥640 是居中对话框，下拽关闭
 * 不是它的语义。TV 遥控器路径完全不走 touch，互不影响。
 *
 * <p>拖过之后要吞掉紧跟着的 click：touchend 落在某个动作按钮上时，
 * 浏览器还是会派发 click —— 用户明明是"拽了半截松手"，不能顺带触发动作。
 */
const dragY = ref(0)
let sy = 0
let lastY = 0
let lastT = 0
let vy = 0
let dragging = false
let suppressClick = false

function dragEnabled(): boolean {
  return typeof window !== 'undefined' && window.innerWidth <= 639
}

function onDragStart(e: TouchEvent) {
  if (!dragEnabled() || e.touches.length !== 1) return
  sy = lastY = e.touches[0].clientY
  lastT = e.timeStamp
  vy = 0
  dragging = true
}

function onDragMove(e: TouchEvent) {
  if (!dragging || e.touches.length !== 1) return
  const el = panel.value
  if (!el) return
  const y = e.touches[0].clientY
  const dy = y - sy
  if (dy <= 0) {
    dragY.value = 0
    el.style.transition = ''
    el.style.transform = ''
    return
  }
  dragY.value = dy
  const dt = e.timeStamp - lastT
  if (dt > 0) vy = (y - lastY) / dt
  lastY = y
  lastT = e.timeStamp
  // 跟手：拖拽期关掉过渡，位移直接写在 transform 上（不用 CSS 变量，免全子树重算）
  el.style.transition = 'none'
  el.style.transform = `translateY(${dy}px)`
}

function onDragEnd() {
  if (!dragging) return
  dragging = false
  const el = panel.value
  if (!el) return
  const dy = dragY.value
  if (dy > 96 || (vy > 0.35 && dy > 32)) {
    // 甩出：沿松手方向滑出屏幕再关（速度继承手指，松手无缝）。
    // ★ 带 代数守卫：200ms 内用户再按菜单键重开面板时，这里的老定时器
    //   不能把新面板顺手关掉。
    suppressClick = true
    const gen = closeGen
    el.style.transition = 'transform 200ms var(--ease-spring)'
    el.style.transform = `translateY(${el.offsetHeight + 24}px)`
    window.setTimeout(() => {
      if (gen !== closeGen) return
      closeTvMenu()
      el.style.transition = ''
      el.style.transform = ''
      dragY.value = 0
    }, 200)
  } else {
    // 弹回
    el.style.transition = 'transform 260ms var(--ease-spring)'
    el.style.transform = ''
    window.setTimeout(() => {
      el.style.transition = ''
    }, 300)
    dragY.value = 0
  }
}

function onClickCapture(e: MouseEvent) {
  if (!suppressClick) return
  e.stopPropagation()
  e.preventDefault()
  suppressClick = false
}
</script>

<template>
  <Transition name="dlg-fade">
    <div
      v-if="tvMenuIsOpen()"
      class="fixed inset-0 z-[120] flex items-end justify-center bg-black/50 px-4 pb-6 sm:items-center sm:pb-0"
      @click.self="closeTvMenu()"
    >
    <!-- data-tv-scope：tv-nav 据此把焦点收窄到面板内，方向键不会跑到背景卡片上 -->
    <div
      ref="panel"
      data-tv-scope
      class="sheet-enter w-full max-w-md overflow-hidden rounded-xl border border-line bg-elevated shadow-2xl"
      role="dialog"
      aria-label="卡片操作"
      @touchstart="onDragStart"
      @touchmove.prevent="onDragMove"
      @touchend="onDragEnd"
      @touchcancel="onDragEnd"
      @click.capture="onClickCapture"
    >
      <div class="border-b border-line px-4 py-2.5 text-[12px] text-ink-3">
        {{ tvMenuTitle() }}
      </div>
      <div class="p-1.5">
        <button
          v-for="a in tvMenuActions()"
          :key="a.label"
          class="flex w-full items-center gap-2 rounded-md px-3 py-2.5 text-left text-sm text-ink-2 transition hover:bg-card-hover hover:text-ink"
          @click="a.run(); closeTvMenu()"
        >
          <span class="flex-1">{{ a.label }}</span>
          <span v-if="a.hint" class="text-[11px] text-ink-3">{{ a.hint }}</span>
        </button>
      </div>
    </div>
    </div>
  </Transition>
</template>

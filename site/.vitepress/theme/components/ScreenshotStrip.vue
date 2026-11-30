<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { withBase } from 'vitepress'

/**
 * 首页「实际界面」轮播。
 *
 * 一次只放一张大图（横滚布局会把 7 张缩到十几厘米宽、观感很差），
 * 左右箭头 / 底部指示点 / 键盘方向键 / 触屏滑动都能切换；
 * 悬停暂停自动轮播，离开继续。
 */
const shots = [
  { src: '/screenshots/preview-1.jpg', cap: '首页 · 继续观看与分类' },
  { src: '/screenshots/preview-2.jpg', cap: '搜索 · 多源结果' },
  { src: '/screenshots/preview-3.jpg', cap: '详情 · 播放源与剧集' },
  { src: '/screenshots/preview-4.jpg', cap: '播放 · 弹幕与选集' },
  { src: '/screenshots/preview-5.jpg', cap: '设置 · 连接与插件' },
]

const index = ref(0)
const paused = ref(false)
let timer = 0
let mounted = false

const current = computed(() => shots[index.value])

function go(i: number) {
  index.value = (i + shots.length) % shots.length
  // 手动切换后重置自动轮播计时，否则计时器和点击叠加会"跳两格"
  if (mounted) startAuto()
}

function next() {
  go(index.value + 1)
}

function prev() {
  go(index.value - 1)
}

function onKey(e: KeyboardEvent) {
  if (e.key === 'ArrowRight') next()
  if (e.key === 'ArrowLeft') prev()
}

// 触屏滑动
let touchX = 0
function onTouchStart(e: TouchEvent) {
  touchX = e.touches[0].clientX
}
function onTouchEnd(e: TouchEvent) {
  const dx = e.changedTouches[0].clientX - touchX
  if (Math.abs(dx) > 44) (dx < 0 ? next : prev)()
}

function startAuto() {
  stopAuto()
  // 不按 prefers-reduced-motion 停自动轮播：系统开了「减少动画」时整块轮播
  // 会变成静态图（实测用户环境如此）。首页主视觉要求始终自动切换。
  timer = window.setInterval(() => {
    if (!paused.value) next()
  }, 4800)
}
function stopAuto() {
  clearInterval(timer)
}

onMounted(() => {
  mounted = true
  startAuto()
  window.addEventListener('keydown', onKey)
})
onBeforeUnmount(() => {
  stopAuto()
  window.removeEventListener('keydown', onKey)
})
</script>

<template>
  <div
    class="mw-carousel"
    role="region"
    aria-roledescription="carousel"
    aria-label="界面截图"
    @mouseenter="paused = true"
    @mouseleave="paused = false"
    @touchstart.passive="onTouchStart"
    @touchend.passive="onTouchEnd"
  >
    <div class="mw-carousel-stage">
      <!-- 所有图叠在同一格做交叉淡入淡出：不换 DOM 节点，不会有位移动画 -->
      <div class="mw-carousel-stack">
        <figure
          v-for="(s, i) in shots"
          :key="s.src"
          class="mw-carousel-figure"
          :class="{ 'is-active': i === index }"
          :aria-hidden="i !== index"
        >
          <img
            :src="withBase(s.src)"
            :alt="s.cap"
            :loading="i === 0 ? 'eager' : 'lazy'"
            decoding="async"
          />
        </figure>
      </div>

      <div class="mw-carousel-meta">
        <Transition name="mw-fade" mode="out-in">
          <span :key="current.cap" class="mw-carousel-cap">{{ current.cap }}</span>
        </Transition>
        <span class="mw-carousel-count">{{ index + 1 }} / {{ shots.length }}</span>
      </div>

      <button class="mw-carousel-arrow is-prev" type="button" aria-label="上一张" @click="prev">
        <svg viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="M10 3 5 8l5 5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
      </button>
      <button class="mw-carousel-arrow is-next" type="button" aria-label="下一张" @click="next">
        <svg viewBox="0 0 16 16" fill="none" aria-hidden="true">
          <path d="m6 3 5 5-5 5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
        </svg>
      </button>
    </div>

    <div class="mw-carousel-dots" role="tablist" aria-label="选择截图">
      <button
        v-for="(s, i) in shots"
        :key="s.src"
        type="button"
        role="tab"
        :aria-selected="i === index"
        :aria-label="s.cap"
        :class="['mw-carousel-dot', i === index ? 'is-on' : '']"
        @click="go(i)"
      />
    </div>
  </div>
</template>

<style scoped>
.mw-carousel {
  position: relative;
}

.mw-carousel-stage {
  position: relative;
  padding: 0 56px;
}

/* 所有图叠在同一格里：切换只改 opacity，不换布局也不位移 */
.mw-carousel-stack {
  display: grid;
}

.mw-carousel-figure {
  grid-area: 1 / 1;
  margin: 0;
  opacity: 0;
  transition: opacity 0.7s ease;
  pointer-events: none;
}

.mw-carousel-figure.is-active {
  opacity: 1;
  pointer-events: auto;
}

.mw-carousel-figure img {
  display: block;
  width: 100%;
  max-height: 560px;
  object-fit: contain;
  object-position: center;
  border: 1px solid var(--mw-line);
  border-radius: 16px;
  background: var(--mw-panel);
}

.mw-carousel-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-top: 12px;
}

.mw-carousel-cap {
  color: var(--mw-text-2);
  font-size: 13px;
}

.mw-carousel-count {
  color: var(--mw-text-3);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 11.5px;
  letter-spacing: 0.08em;
}

.mw-carousel-arrow {
  position: absolute;
  top: 42%;
  display: grid;
  place-items: center;
  width: 40px;
  height: 40px;
  border: 1px solid var(--mw-line-strong);
  border-radius: 999px;
  background: var(--mw-panel);
  color: var(--mw-text-2);
  cursor: pointer;
  transform: translateY(-50%);
  transition: color 0.2s ease, border-color 0.2s ease, background 0.2s ease;
}

.mw-carousel-arrow:hover {
  color: var(--mw-cyan);
  border-color: var(--mw-cyan);
  background: var(--mw-panel-hover);
}

.mw-carousel-arrow svg {
  width: 16px;
  height: 16px;
}

.mw-carousel-arrow.is-prev {
  left: 0;
}

.mw-carousel-arrow.is-next {
  right: 0;
}

.mw-carousel-dots {
  display: flex;
  justify-content: center;
  gap: 8px;
  margin-top: 16px;
}

.mw-carousel-dot {
  width: 8px;
  height: 8px;
  padding: 0;
  border: 0;
  border-radius: 999px;
  background: var(--mw-line-strong);
  cursor: pointer;
  transition: width 0.25s ease, background 0.25s ease;
}

.mw-carousel-dot.is-on {
  width: 22px;
  background: var(--mw-cyan);
}

/* 说明文字淡入淡出（图片本身由 is-active 的 opacity 过渡负责） */
.mw-fade-enter-active,
.mw-fade-leave-active {
  transition: opacity 0.35s ease;
}

.mw-fade-enter-from,
.mw-fade-leave-to {
  opacity: 0;
}

@media (max-width: 900px) {
  .mw-carousel-stage {
    padding: 0 44px;
  }

  .mw-carousel-figure img {
    max-height: 420px;
  }

  .mw-carousel-arrow {
    width: 34px;
    height: 34px;
  }
}

@media (max-width: 640px) {
  .mw-carousel-stage {
    padding: 0;
  }

  .mw-carousel-arrow {
    top: 40%;
    width: 34px;
    height: 34px;
    background: rgba(0, 0, 0, 0.45);
  }

  .mw-carousel-arrow.is-prev {
    left: 10px;
  }

  .mw-carousel-arrow.is-next {
    right: 10px;
  }
}
</style>

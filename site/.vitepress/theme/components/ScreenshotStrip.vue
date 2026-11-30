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
  { src: '/screenshots/player-danmaku.png', cap: '播放页 · 弹幕与选集' },
  { src: '/screenshots/tv.png', cap: 'TV 首页 · 遥控器焦点' },
  { src: '/screenshots/android-phone.png', cap: '安卓手机 · 竖屏' },
  { src: '/screenshots/live-panel.png', cap: '直播 · 频道面板' },
  { src: '/screenshots/library-empty.png', cap: '片库 · 本地目录' },
  { src: '/screenshots/settings-source.png', cap: '设置 · 源与配置' },
  { src: '/screenshots/ai-panel.png', cap: 'AI 助手 · 本地判断' },
]

const index = ref(0)
const paused = ref(false)
let timer = 0

const current = computed(() => shots[index.value])

function go(i: number) {
  index.value = (i + shots.length) % shots.length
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
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return
  timer = window.setInterval(() => {
    if (!paused.value) next()
  }, 5200)
}
function stopAuto() {
  clearInterval(timer)
}

onMounted(() => {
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
      <Transition name="mw-shot" mode="out-in">
        <figure :key="current.src" class="mw-carousel-figure">
          <img
            :src="withBase(current.src)"
            :alt="current.cap"
            loading="lazy"
            decoding="async"
          />
          <figcaption>
            <span class="mw-carousel-cap">{{ current.cap }}</span>
            <span class="mw-carousel-count">{{ index + 1 }} / {{ shots.length }}</span>
          </figcaption>
        </figure>
      </Transition>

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

.mw-carousel-figure {
  /* 宽度跟着图片走：竖屏图收窄时，下面的标题行也跟着收窄，不悬空 */
  display: flex;
  flex-direction: column;
  width: fit-content;
  max-width: 100%;
  margin: 0 auto;
}

/* 按原图比例收放：竖屏截图收窄居中，横屏截图铺满，不留大片空底 */
.mw-carousel-figure img {
  display: block;
  width: auto;
  max-width: 100%;
  max-height: 560px;
  object-fit: contain;
  border: 1px solid var(--mw-line);
  border-radius: 16px;
  background: var(--mw-panel);
}

.mw-carousel-figure figcaption {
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

/* 切换动效 */
.mw-shot-enter-active,
.mw-shot-leave-active {
  transition: opacity 0.28s ease, transform 0.28s ease;
}

.mw-shot-enter-from {
  opacity: 0;
  transform: translateX(18px);
}

.mw-shot-leave-to {
  opacity: 0;
  transform: translateX(-14px);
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
    top: auto;
    bottom: 30px;
    transform: none;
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

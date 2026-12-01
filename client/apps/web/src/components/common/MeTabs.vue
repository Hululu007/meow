<script setup lang="ts">
import { useRouter } from 'vue-router'

/**
 * 「我的」三页签：观看历史 / 我的收藏 / 片库。
 *
 * <p>★ 2026-11-30 二次调整（用户口径）：底栏第 4 项从「片库」改回「设置」
 * —— 片库是内容、放在「我的」里更顺；设置是工具，回到一级入口。
 * 于是页签第三段从「设置」换成「片库」。
 *
 * <p><b>为什么是共用组件</b>：/me（MeView）和 /library（LibraryView）都要
 * 显示同一条 —— 三个分区在哪都可见，点击/横滑切换后的状态跟着 URL 走。
 *
 * <p><b>导航语义</b>：三段都是同层切换，一律 `router.replace`。
 * 历史 ↔ 收藏是同一个路由的 query；片库是独立路由（它的目录层级要写进 URL，
 * 内嵌会把 `?tab=` 抹掉，见 MeView 顶部注释）。用 replace 不压返回栈，
 * 左右滑几次也不会让返回键要按很多下。
 *
 * <p>组件不持有状态：active 由调用方给（MeView 传自己的分区，
 * LibraryView 恒传 'library'）。
 */
const props = defineProps<{ active: 'history' | 'favorites' | 'library' }>()
const router = useRouter()
</script>

<template>
  <!--
    竖屏专用（2026-12-01 用户口径）：横屏时片库/历史/收藏从顶栏进入，
    顶部不再出现这条 历史/收藏/片库 页签；`landscape:hidden` 在 CSS 层收口，
    MeView / LibraryView 的左右滑手势也同步按方向禁用（见 useSwipeTabs enabled）。
  -->
  <div class="mb-4 flex gap-1 rounded-full border border-line bg-card p-1 landscape:hidden" role="tablist">
    <button
      type="button"
      role="tab"
      :aria-selected="props.active === 'history'"
      class="flex-1 rounded-full py-2.5 text-sm transition"
      :class="
        props.active === 'history'
          ? 'bg-accent font-medium text-on-accent'
          : 'text-ink-2 hover:bg-card-hover hover:text-ink'
      "
      @click="router.replace({ name: 'me' })"
    >
      观看历史
    </button>
    <button
      type="button"
      role="tab"
      :aria-selected="props.active === 'favorites'"
      class="flex-1 rounded-full py-2.5 text-sm transition"
      :class="
        props.active === 'favorites'
          ? 'bg-accent font-medium text-on-accent'
          : 'text-ink-2 hover:bg-card-hover hover:text-ink'
      "
      @click="router.replace({ name: 'me', query: { tab: 'favorites' } })"
    >
      我的收藏
    </button>
    <button
      type="button"
      role="tab"
      :aria-selected="props.active === 'library'"
      class="flex-1 rounded-full py-2.5 text-sm transition"
      :class="
        props.active === 'library'
          ? 'bg-accent font-medium text-on-accent'
          : 'text-ink-2 hover:bg-card-hover hover:text-ink'
      "
      @click="router.replace({ name: 'library' })"
    >
      片库
    </button>
  </div>
</template>

<script setup lang="ts">
/**
 * 诊断中心：链路 / 指标 / 体检 / 诊断包。
 *
 * 为什么独立成页而不是塞进日志页：
 *   · 日志是"行"，链路是"树"，两种浏览方式（轮询/展开）互斥；
 *   · TV 上多一层页签比多一个页面更难返回，独立路由更容易加返回键兜底。
 *
 * 数据全部只读：/api/trace、/api/metrics、meowDoctor、/api/diagnostics/bundle。
 * 不在这里做任何写操作（重置健康/清缓存仍在设置页，需用户确认）。
 */
import { computed, onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { apiBase } from '@/api'
import { listTraces, type TraceRecord } from '@/trace'
import { meowDoctor, type DoctorCheck } from '@/ai/traceTools'
import { readClientLogs, readEvents } from '@/api/logs'

const router = useRouter()

type Tab = 'trace' | 'metrics' | 'doctor' | 'bundle'
const tab = ref<Tab>('trace')

const loading = ref(true)
const error = ref('')

interface SpanView {
  stage: string
  ok: boolean
  code?: string
  startMs: number
  durMs: number
  site?: string
}
interface TraceView {
  traceId: string
  scene: string
  goal: string
  startedAt: number
  endedAt: number
  ok: boolean
  code?: string
  spanCount?: number
  spans?: SpanView[]
  fails?: SpanView[]
  subject?: Record<string, string>
}

const traces = ref<TraceView[]>([])
const activeId = ref('')
const metricStages = ref<Array<{ stage: string; calls: number; fails: number; failRate: number; p95: number; avgMs: number }>>([])
const traceStats = ref<{ count?: number; dropped?: number; file?: string }>({})
const checks = ref<DoctorCheck[]>([])
const doctorBusy = ref(false)

const active = computed(() => traces.value.find((t) => t.traceId === activeId.value) || null)

/** 瀑布图时间轴：以这条链路的最大结束时间为宽度基准。 */
const timelineMax = computed(() => {
  const t = active.value
  if (!t || !t.spans?.length) return 1
  return Math.max(1, ...t.spans.map((s) => s.startMs + s.durMs))
})

function clock(at: number): string {
  if (!at) return '—'
  try {
    return new Date(at).toLocaleTimeString('zh-CN', { hour12: false })
  } catch {
    return '—'
  }
}

function durText(ms: number): string {
  if (ms >= 60_000) return `${(ms / 60_000).toFixed(1)}m`
  if (ms >= 1000) return `${(ms / 1000).toFixed(1)}s`
  return `${Math.round(ms)}ms`
}

function stageLabel(s: string): string {
  const m: Record<string, string> = {
    'ui.action': '界面动作',
    http: 'HTTP',
    detail: '详情',
    'play.resolve': '取播放地址',
    'play.attempt': '线路尝试',
    parse: '解析',
    'line.probe': '线路预检',
    'stream.frag': '分片',
    'player.start': '起播',
    'player.error': '播放器错误',
    'search.group': '聚合搜索',
    'danmaku.search': '弹幕搜索',
    'poster.fetch': '海报',
    'transcode.job': '转码',
  }
  return m[s] || s
}

function localToView(t: TraceRecord): TraceView {
  return {
    traceId: t.traceId,
    scene: t.scene,
    goal: t.goal,
    startedAt: t.startedAt,
    endedAt: t.endedAt,
    ok: t.ok,
    code: t.code,
    spanCount: t.spans.length,
    spans: t.spans.map((s) => ({
      stage: s.stage,
      ok: s.ok,
      code: s.code,
      startMs: s.startMs,
      durMs: s.durMs,
      site: s.site,
    })),
    fails: t.spans
      .filter((s) => !s.ok)
      .slice(0, 8)
      .map((s) => ({
        stage: s.stage,
        ok: s.ok,
        code: s.code,
        startMs: s.startMs,
        durMs: s.durMs,
      })),
    subject: t.subject as Record<string, string> | undefined,
  }
}

async function loadTraces(): Promise<void> {
  loading.value = true
  error.value = ''
  const local = listTraces(30).map(localToView)
  try {
    const r = await fetch(`${apiBase()}/api/trace?limit=50`)
    if (!r.ok) throw new Error(`HTTP ${r.status}`)
    const j = (await r.json()) as {
      ok: boolean
      items?: TraceView[]
      stats?: { count?: number; dropped?: number; file?: string }
    }
    traceStats.value = j.stats || {}
    // 本地优先（有 subject/完整 span），服务端同 id 的跳过
    const seen = new Set(local.map((t) => t.traceId))
    const merged = [...local]
    for (const t of j.items || []) {
      if (!t?.traceId || seen.has(t.traceId)) continue
      seen.add(t.traceId)
      merged.push(t)
    }
    merged.sort((a, b) => (b.startedAt || 0) - (a.startedAt || 0))
    traces.value = merged.slice(0, 50)
    if (!activeId.value && traces.value.length) activeId.value = traces.value[0].traceId
  } catch (e) {
    // 后端旧/不可达时仍展示本地链路，不整页报错
    traces.value = local
    error.value = e instanceof Error ? e.message : String(e)
  } finally {
    loading.value = false
  }
}

async function loadMetrics(): Promise<void> {
  try {
    const r = await fetch(`${apiBase()}/api/metrics`)
    if (!r.ok) throw new Error(`HTTP ${r.status}`)
    const j = (await r.json()) as { stages?: Record<string, any> }
    metricStages.value = Object.keys(j.stages || {})
      .map((k) => ({
        stage: k,
        calls: Number(j.stages?.[k]?.calls || 0),
        fails: Number(j.stages?.[k]?.fails || 0),
        failRate: Number(j.stages?.[k]?.failRate || 0),
        p95: Number(j.stages?.[k]?.p95 || 0),
        avgMs: Number(j.stages?.[k]?.avgMs || 0),
      }))
      .sort((a, b) => b.calls - a.calls)
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  }
}

async function runDoctor(): Promise<void> {
  doctorBusy.value = true
  try {
    const r = await meowDoctor()
    checks.value = (r.data?.checks || []) as DoctorCheck[]
  } finally {
    doctorBusy.value = false
  }
}

/** 诊断包下载：带写令牌（自部署设了 authToken 时 GET 也要带）。 */
/** 诊断包里的 URL 去掉 query（可能有 token），只留 origin+path。 */
function redactText(s: string): string {
  return String(s || '').replace(/https?:\/\/[^\s"'<>]+/g, (u) => {
    try {
      const x = new URL(u)
      return x.origin + x.pathname
    } catch {
      return u.split('?')[0]
    }
  })
}

/** 前端现场：客户端事件、网络失败、原生网关状态/崩溃记录。 */
function clientSnapshot(): Record<string, unknown> {
  const events = [...readClientLogs(), ...readEvents()]
    .sort((a, b) => a.at - b.at)
    .slice(-300)
    .map((e) => ({
      at: e.at,
      level: e.level,
      tag: e.tag,
      text: redactText(String(e.text || '')).slice(0, 800),
    }))
  let native: Record<string, unknown> | null = null
  try {
    const tv = (window as unknown as {
      meowTv?: { connState?: () => string; crashLog?: () => string }
    }).meowTv
    const raw = tv?.connState?.()
    native = {
      conn: raw ? JSON.parse(raw) : null,
      crash: redactText(String(tv?.crashLog?.() || '')).slice(0, 4000),
    }
  } catch {
    native = null
  }
  return { generatedAt: Date.now(), route: location.hash, events, native }
}

/** 诊断包下载：先把客户端现场 POST 给后端，再取 zip（包内含 client.json）。 */
async function downloadBundle(): Promise<void> {
  try {
    const token = localStorage.getItem('meow.authToken') || ''
    const headers: Record<string, string> = {}
    if (token) headers['X-Meow-Token'] = token
    try {
      await fetch(`${apiBase()}/api/diagnostics/client`, {
        method: 'POST',
        headers: { ...headers, 'Content-Type': 'application/json' },
        body: JSON.stringify(clientSnapshot()),
      })
    } catch {
      /* 旧后端没有这个端点：仍然下载服务端部分 */
    }
    const r = await fetch(`${apiBase()}/api/diagnostics/bundle`, {
      headers: token ? { 'X-Meow-Token': token } : undefined,
    })
    if (!r.ok) throw new Error(`HTTP ${r.status}`)
    const blob = await r.blob()
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'meow-diagnostics.zip'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 5000)
  } catch (e) {
    error.value = e instanceof Error ? e.message : String(e)
  }
}

function refresh(): void {
  if (tab.value === 'trace') void loadTraces()
  else if (tab.value === 'metrics') void loadMetrics()
  else if (tab.value === 'doctor') void runDoctor()
}

onMounted(() => {
  void loadTraces()
  void loadMetrics()
})
</script>

<template>
  <div class="mx-auto w-full max-w-[80rem] px-4 py-5">
    <div class="mb-3 flex flex-wrap items-center gap-2">
      <button class="rounded-md px-2 py-1 text-[11px] text-ink-3 hover:text-ink" @click="router.back()">
        ← 返回
      </button>
      <h1 class="text-lg font-medium">诊断中心</h1>
      <span class="text-[11px] text-ink-3">
        链路 {{ traces.length }} 条
        <template v-if="traceStats.dropped"> · 已丢弃 {{ traceStats.dropped }}</template>
      </span>
      <div class="ml-auto flex items-center gap-1.5">
        <button
          class="rounded-md bg-card px-2.5 py-1 text-[11px] text-ink-3 transition hover:bg-card-hover"
          @click="refresh"
        >
          刷新
        </button>
        <button
          class="rounded-md bg-card px-2.5 py-1 text-[11px] text-ink-3 transition hover:bg-card-hover"
          @click="router.push('/logs')"
        >
          运行日志
        </button>
      </div>
    </div>

    <div class="mb-3 flex flex-wrap items-center gap-1.5">
      <button
        v-for="t in (['trace', 'metrics', 'doctor', 'bundle'] as const)"
        :key="t"
        class="rounded-md px-2.5 py-1 text-[11px] transition"
        :class="tab === t ? 'bg-accent text-on-accent' : 'bg-card text-ink-3 hover:bg-card-hover'"
        @click="tab = t; refresh()"
      >
        {{ t === 'trace' ? '链路' : t === 'metrics' ? '指标' : t === 'doctor' ? '体检' : '诊断包' }}
      </button>
    </div>

    <p v-if="error" class="mb-3 rounded-md bg-warn/15 px-3 py-2 text-[11px] text-warn">
      {{ error }}（本端链路仍可查看）
    </p>

    <!-- 链路 -->
    <!--
      ★ data-tv-col：lg 下是「左列表 + 右详情」两栏，左列表还是独立滚动容器。
      TV 上下键按"同一滚动区"隔离后，列表走到头会走跨区兜底落进右栏详情
      （设置页同款问题）；左右键才是换栏。宽屏电视 1138px ≥ lg，这里会命中。
    -->
    <div v-if="tab === 'trace'" class="grid gap-3 lg:grid-cols-[22rem_1fr]">
      <div data-tv-col="diag-list" class="max-h-[70vh] overflow-auto rounded-lg border border-line bg-card">
        <p v-if="loading" class="px-3 py-4 text-[11px] text-ink-3">读取中…</p>
        <p v-else-if="!traces.length" class="px-3 py-4 text-[11px] text-ink-3">
          还没有链路。去播放一集（或复现一次问题），这里会出现完整过程。
        </p>
        <button
          v-for="t in traces"
          :key="t.traceId"
          class="block w-full border-b border-line/60 px-3 py-2 text-left transition hover:bg-card-hover"
          :class="activeId === t.traceId ? 'bg-accent/10' : ''"
          @click="activeId = t.traceId"
        >
          <div class="flex items-center gap-2 text-[11px]">
            <span
              class="inline-block h-1.5 w-1.5 shrink-0 rounded-full"
              :class="t.ok ? 'bg-ok' : 'bg-hot'"
            />
            <span class="truncate text-ink">{{ t.scene }}/{{ t.goal || '—' }}</span>
            <span class="ml-auto shrink-0 text-ink-3">{{ clock(t.startedAt) }}</span>
          </div>
          <div class="mt-0.5 truncate text-[10px] text-ink-3">
            {{ t.traceId }} · {{ t.spanCount || (t.spans || []).length }} 段
            <template v-if="!t.ok && t.code"> · {{ t.code }}</template>
          </div>
        </button>
      </div>

      <div data-tv-col="diag-detail" class="min-w-0 rounded-lg border border-line bg-card p-3">
        <p v-if="!active" class="text-[11px] text-ink-3">左侧选一条链路。</p>
        <template v-else>
          <div class="mb-2 flex flex-wrap items-center gap-2 text-[11px]">
            <span class="font-medium text-ink">{{ active.scene }}/{{ active.goal }}</span>
            <span
              class="rounded px-1.5 py-0.5"
              :class="active.ok ? 'bg-ok/15 text-ok' : 'bg-hot/15 text-hot'"
            >
              {{ active.ok ? '正常' : '失败' }}{{ active.code ? ' · ' + active.code : '' }}
            </span>
            <span class="text-ink-3">{{ active.traceId }}</span>
            <span v-if="active.subject?.ep" class="text-ink-3">第 {{ active.subject.ep }} 集</span>
            <span v-if="active.subject?.line" class="text-ink-3">线路 {{ active.subject.line }}</span>
          </div>

          <!-- 失败优先：先给结论，再看瀑布 -->
          <div v-if="active.fails?.length" class="mb-3 rounded-md bg-hot/8 px-2.5 py-2">
            <p class="text-[11px] text-hot">断在：</p>
            <p v-for="(f, i) in active.fails" :key="i" class="mt-0.5 text-[11px] text-ink-2">
              {{ stageLabel(f.stage) }}（{{ f.stage }}）{{ f.code ? ' · ' + f.code : '' }}
              · {{ durText(f.durMs) }}
            </p>
          </div>

          <div class="space-y-1">
            <div v-for="(s, i) in active.spans || []" :key="i">
              <div class="flex items-center gap-2 text-[11px]">
                <span class="w-24 shrink-0 truncate" :class="s.ok ? 'text-ink-2' : 'text-hot'">
                  {{ stageLabel(s.stage) }}
                </span>
                <span class="w-14 shrink-0 text-right text-ink-3">{{ durText(s.durMs) }}</span>
                <div class="relative h-2 min-w-0 flex-1 overflow-hidden rounded bg-white/5">
                  <div
                    class="absolute top-0 h-full rounded"
                    :class="s.ok ? 'bg-accent/60' : 'bg-hot/70'"
                    :style="{
                      left: Math.min(100, (s.startMs / timelineMax) * 100) + '%',
                      width: Math.max(1.5, (s.durMs / timelineMax) * 100) + '%',
                    }"
                  />
                </div>
              </div>
              <p v-if="s.code" class="ml-24 pl-2 text-[10px] text-ink-3">{{ s.code }}</p>
            </div>
          </div>
        </template>
      </div>
    </div>

    <!-- 指标 -->
    <div v-else-if="tab === 'metrics'" class="overflow-auto rounded-lg border border-line bg-card">
      <table class="w-full text-left text-[11px]">
        <thead class="text-ink-3">
          <tr class="border-b border-line">
            <th class="px-3 py-2 font-normal">阶段</th>
            <th class="px-3 py-2 text-right font-normal">调用</th>
            <th class="px-3 py-2 text-right font-normal">失败</th>
            <th class="px-3 py-2 text-right font-normal">失败率</th>
            <th class="px-3 py-2 text-right font-normal">p95</th>
            <th class="px-3 py-2 text-right font-normal">均值</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="s in metricStages" :key="s.stage" class="border-b border-line/50">
            <td class="px-3 py-1.5 text-ink-2">{{ s.stage }}</td>
            <td class="px-3 py-1.5 text-right text-ink-3">{{ s.calls }}</td>
            <td class="px-3 py-1.5 text-right" :class="s.fails ? 'text-hot' : 'text-ink-3'">
              {{ s.fails }}
            </td>
            <td class="px-3 py-1.5 text-right" :class="s.failRate > 0.1 ? 'text-warn' : 'text-ink-3'">
              {{ (s.failRate * 100).toFixed(1) }}%
            </td>
            <td class="px-3 py-1.5 text-right text-ink-3">{{ durText(s.p95) }}</td>
            <td class="px-3 py-1.5 text-right text-ink-3">{{ durText(s.avgMs) }}</td>
          </tr>
          <tr v-if="!metricStages.length">
            <td colspan="6" class="px-3 py-4 text-ink-3">还没有指标（重启后清零，后端每次请求都会累计）。</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 体检 -->
    <div v-else-if="tab === 'doctor'" class="space-y-1.5">
      <div class="mb-2 flex items-center gap-2">
        <button
          class="rounded-md bg-accent px-3 py-1 text-[11px] text-on-accent disabled:opacity-50"
          :disabled="doctorBusy"
          @click="runDoctor"
        >
          {{ doctorBusy ? '检查中…' : '重新体检' }}
        </button>
        <span class="text-[11px] text-ink-3">
          {{ checks.length ? `${checks.filter((c) => !c.ok).length} 项异常 / 共 ${checks.length} 项` : '未运行' }}
        </span>
      </div>
      <div
        v-for="c in checks"
        :key="c.id"
        class="flex flex-wrap items-center gap-2 rounded-md border border-line bg-card px-3 py-2 text-[11px]"
      >
        <span class="inline-block h-1.5 w-1.5 rounded-full" :class="c.ok ? 'bg-ok' : 'bg-hot'" />
        <span class="w-28 shrink-0 text-ink">{{ c.title }}</span>
        <span class="min-w-0 flex-1 truncate text-ink-3">{{ c.detail }}</span>
        <span :class="c.ok ? 'text-ok' : 'text-hot'">{{ c.ok ? '通过' : '异常' }}</span>
      </div>
    </div>

    <!-- 诊断包 -->
    <div v-else class="rounded-lg border border-line bg-card p-4">
      <p class="text-[12px] text-ink-2">
        导出一个 zip：后端日志、最近链路、阶段指标、健康/站点快照。
      </p>
      <p class="mt-1 text-[11px] text-ink-3">
        链路只保留 stage/耗时/失败码/源 key，URL 只留 host，片名只留 hash；token 与完整媒体地址不会进包。
      </p>
      <button
        class="mt-3 rounded-md bg-accent px-3 py-1.5 text-[12px] text-on-accent"
        @click="downloadBundle"
      >
        下载诊断包
      </button>
    </div>
  </div>
</template>

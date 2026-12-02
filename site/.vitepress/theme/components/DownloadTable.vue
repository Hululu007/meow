<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

/**
 * 安装指南「装好它」里的文件表：每行带一个版本化直链。
 *
 * 直接写成 markdown 表不行——Release 资产名带版本号，写死会过期；
 * 所以表格由清单驱动（updates 分支的 packages.json），版本号实时取。
 * 清单拉不到时不给按钮，只留文件名占位。
 */
const props = defineProps<{
  platform: 'fnos' | 'tv' | 'pc' | 'macos'
}>()

const MANIFEST =
  'https://raw.githubusercontent.com/upchr/meow/updates/packages.json'
const RELEASES = 'https://github.com/upchr/meow/releases/latest'

const ver = ref('')

onMounted(async () => {
  try {
    const res = await fetch(MANIFEST, { cache: 'no-store' })
    if (!res.ok) throw new Error(String(res.status))
    const data = await res.json()
    ver.value =
      data.packages?.['meow-pc']?.version ||
      data.packages?.['meow-tv']?.version ||
      ''
  } catch {
    /* 断网 / 代理限制：只显示文件名，细链以 Releases 页为准 */
  }
})

type Row = { file: string; note: string; href?: string }

function href(file: (v: string) => string) {
  const v = ver.value
  return v ? `${RELEASES}/download/${file(v)}` : ''
}

// 必须是 computed：版本号是挂载后异步取回来的，普通数组会永远停在空版本。
const rows = computed<Row[]>(() => {
  const table: Record<string, Row[]> = {
    fnos: [
      { file: 'MeowTV_01_fnos_x86_%v.fpk', note: 'x86_64', href: href((v) => `MeowTV_01_fnos_x86_${v}.fpk`) },
      { file: 'MeowTV_01_fnos_arm_%v.fpk', note: 'arm64', href: href((v) => `MeowTV_01_fnos_arm_${v}.fpk`) },
    ],
    tv: [
      { file: 'MeowTV_02_tv_%v.apk', note: '通用包 · Android 8.0+（手机 / 平板同包）', href: href((v) => `MeowTV_02_tv_${v}.apk`) },
    ],
    pc: [
      { file: 'MeowTV_04_win_setup_%v.exe', note: 'NSIS 安装版，带开始菜单与卸载项', href: href((v) => `MeowTV_04_win_setup_${v}.exe`) },
      { file: 'MeowTV_04_win_bare_%v.exe', note: '免安装版，单个 exe 直接运行', href: href((v) => `MeowTV_04_win_bare_${v}.exe`) },
    ],
    macos: [
      { file: 'MeowTV_05_macos_arm64_%v.dmg', note: 'Apple 芯片（M1 / M2 / M3 / M4）', href: href((v) => `MeowTV_05_macos_arm64_${v}.dmg`) },
      { file: 'MeowTV_05_macos_x64_%v.dmg', note: 'Intel Mac', href: href((v) => `MeowTV_05_macos_x64_${v}.dmg`) },
    ],
  }
  return table[props.platform]
})
</script>

<template>
  <table class="mw-dlt">
    <thead>
      <tr>
        <th>文件</th>
        <th>说明</th>
        <th class="mw-dlt-dl">下载</th>
      </tr>
    </thead>
    <tbody>
      <tr v-for="r in rows" :key="r.file">
        <td>
          <code>{{ r.file.replace('%v', ver || '<版本>') }}</code>
        </td>
        <td>{{ r.note }}</td>
        <td class="mw-dlt-dl">
          <a v-if="r.href" class="mw-dlt-btn" :href="r.href" target="_blank" rel="noreferrer"
            >下载</a
          >
          <span v-else class="mw-dlt-na">见 Releases</span>
        </td>
      </tr>
    </tbody>
  </table>
</template>

<style scoped>
.mw-dlt-dl {
  width: 82px;
  white-space: nowrap;
}

.mw-dlt-btn {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 60px;
  padding: 3px 10px;
  border-radius: 6px;
  background: linear-gradient(135deg, #7ef8ea, #03dac5 48%, #00b9a8);
  color: #04120f;
  font-size: 12px;
  font-weight: 700;
  text-decoration: none;
}

.mw-dlt-btn:hover {
  filter: brightness(1.07);
}

html.dark .mw-dlt-btn {
  border: 1px solid rgba(3, 218, 197, 0.72);
  background: rgba(3, 218, 197, 0.2);
  color: var(--mw-cyan);
}

html.dark .mw-dlt-btn:hover {
  border-color: var(--mw-cyan);
  background: rgba(3, 218, 197, 0.3);
}

.mw-dlt-na {
  color: var(--mw-text-3);
  font-size: 12px;
}
</style>

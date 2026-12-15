<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import LocalApprovalPagination from './LocalApprovalPagination.vue'
import { unwrapResponse } from '../utils'
import {
  requestError, requestMediaCategory, requestMediaSummaries, requestPriorityLevels,
  rejectionSummaries, uniqueRequestRows,
} from '../localApprovalDisplay'

const props = defineProps({
  api: { type: Object, required: true },
  pluginBase: { type: String, required: true },
  recordTab: { type: String, default: 'requests' },
  hidePriorityFilterRecords: { type: Boolean, default: false },
})
const emit = defineEmits(['loading-change'])
const filters = ref({ query: '', media_type: '', status: '' })
const page = ref(1)
const loading = ref(false)
const error = ref('')
const result = ref({ items: [], total: 0 })
const rows = computed(() => props.recordTab === 'requests'
  ? uniqueRequestRows(result.value.items).map(row => ({
    ...row, mediaSummaries: requestMediaSummaries(row), rejectionSummaries: rejectionSummaries(row),
  }))
  : result.value.items)
let generation = 0

async function refresh() {
  const current = ++generation
  loading.value = true
  emit('loading-change', true)
  error.value = ''
  const query = new URLSearchParams({
    kind: props.recordTab,
    query: filters.value.query || '',
    media_type: filters.value.media_type || '',
    status: filters.value.status || '',
    page: String(page.value),
    page_size: '20',
  })
  if (props.recordTab === 'requests' && props.hidePriorityFilterRecords) query.set('hide_priority', 'true')
  try {
    const data = unwrapResponse(await props.api.get(`${props.pluginBase}/local-approval/records?${query}`))
    if (current !== generation) return
    result.value = data || { items: [], total: 0 }
    page.value = data?.page || 1
  } catch (failure) {
    if (current === generation) error.value = failure?.message || '读取本机资源记录失败'
  } finally {
    if (current === generation) {
      loading.value = false
      emit('loading-change', false)
    }
  }
}

function timestamp(value) {
  if (!value) return '-'
  const date = new Date(Number(value) * 1000)
  return Number.isNaN(date.getTime()) ? '-' : new Intl.DateTimeFormat('zh-CN', {
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit',
    hourCycle: 'h23',
  }).format(date)
}

const phaseNames = {
  requesting: '本机审批中', reserved: '已批准', adding: '添加中', awaiting_start: '等待启动',
  awaiting_qb_files: '等待 QB 文件清单', queued: '下载中', completed: '已完成',
  released: '已释放', rejected: '已过滤', uncertain: '待核验', slow_cancel_pending: '低速处理中',
}
const statusOptions = computed(() => [
  { value: '', title: '全部状态' },
  ...['completed', 'queued', 'uncertain', 'released', 'rejected']
    .map(value => ({ value, title: phaseNames[value] })),
])
const mediaTypes = [
  { value: '', title: '全部类型' },
  { value: 'tv', title: '剧集' },
  { value: 'movie', title: '电影' },
]

watch(() => [props.recordTab, filters.value.query, filters.value.media_type, filters.value.status,
  props.hidePriorityFilterRecords], () => {
  page.value = 1
  refresh()
})
onMounted(refresh)
defineExpose({ refresh })
</script>

<template>
  <section class="local-approval">
    <VAlert v-if="error" type="error" variant="tonal" density="compact">{{ error }}</VAlert>
    <div class="local-approval__filters">
      <VTextField v-model="filters.query" label="搜索记录" prepend-inner-icon="mdi-magnify"
        clearable maxlength="200" density="comfortable" hide-details />
      <VSelect v-model="filters.media_type" label="类型" :items="mediaTypes"
        item-title="title" item-value="value" density="comfortable" hide-details />
      <VSelect v-model="filters.status" label="状态" :items="statusOptions"
        item-title="title" item-value="value" density="comfortable" hide-details />
    </div>
    <div v-if="loading && !rows.length" class="text-body-2 text-medium-emphasis">正在读取本机记录…</div>
    <div v-else-if="!rows.length" class="text-body-2 text-medium-emphasis">暂无匹配记录</div>
    <article v-for="row in rows" :key="row.request_id || row.id" class="local-approval__row">
      <template v-if="recordTab === 'requests'">
        <div class="local-approval__head">
          <strong>{{ row.mediaSummaries?.join(' / ') || row.title }}</strong>
          <span class="local-approval__state">{{ phaseNames[row.phase] || row.phase }}</span>
        </div>
        <p class="local-approval__meta">
          {{ timestamp(row.created) }} · {{ row.site_name || '站点未知' }}
          <span v-if="requestPriorityLevels(row)"> · {{ requestPriorityLevels(row) }}</span>
          <span v-if="requestMediaCategory(row)"> · {{ requestMediaCategory(row) }}</span>
        </p>
        <p v-if="row.release_reason" class="local-approval__meta">释放原因：{{ row.release_reason }}</p>
        <p v-if="requestError(row)" class="local-approval__error">{{ requestError(row) }}</p>
        <p v-for="(reason, index) in row.rejectionSummaries" :key="index" class="local-approval__meta">
          {{ reason }}
        </p>
        <small>申请 {{ row.request_id }}</small>
      </template>
      <template v-else>
        <div class="local-approval__head">
          <strong>{{ row.media_title || row.title }}</strong>
          <span class="local-approval__state">{{ phaseNames[row.state] || row.state }}</span>
        </div>
        <p class="local-approval__meta">
          {{ timestamp(row.created) }} · {{ row.site_name || '站点未知' }}
          · {{ row.specs?.resolution || '规格未知' }} · {{ row.label || '本机' }}
        </p>
        <small>记录 {{ row.id }}</small>
      </template>
    </article>
    <LocalApprovalPagination v-model="page" :total="result.total" @update:model-value="refresh" />
  </section>
</template>

<style scoped>
.local-approval { display: grid; gap: 12px; min-inline-size: 0; }
.local-approval__filters { display: grid; grid-template-columns: minmax(0, 1fr) minmax(120px, 180px) minmax(120px, 180px); gap: 10px; }
.local-approval__row { display: grid; gap: 6px; padding-block: 14px; border-block-end: 1px solid rgba(var(--v-border-color), var(--v-border-opacity)); min-inline-size: 0; }
.local-approval__head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; min-inline-size: 0; }
.local-approval__head strong { min-inline-size: 0; overflow-wrap: anywhere; }
.local-approval__state { flex: 0 0 auto; color: rgb(var(--v-theme-primary)); }
.local-approval__meta, .local-approval small { margin: 0; color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity)); overflow-wrap: anywhere; }
.local-approval__error { margin: 0; color: rgb(var(--v-theme-error)); }
@media (max-width: 600px) {
  .local-approval__filters { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .local-approval__filters > :first-child { grid-column: 1 / -1; }
}
</style>

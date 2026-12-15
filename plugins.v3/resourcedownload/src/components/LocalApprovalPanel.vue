<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import LocalApprovalPagination from './LocalApprovalPagination.vue'
import { unwrapResponse } from '../utils'
import {
  requestError, requestMediaCategory, requestMediaSummaries, requestPriorityLevels,
  rejectionSummaries, resourceVersionGroups, uniqueRequestRows,
} from '../localApprovalDisplay'

const props = defineProps({
  api: { type: Object, required: true },
  pluginBase: { type: String, required: true },
  recordTab: { type: String, default: 'requests' },
  hidePriorityFilterRecords: { type: Boolean, default: false },
})
const emit = defineEmits(['loading-change'])
const filters = ref({ query: '', site: '', category: '', status: '' })
const page = ref(1)
const loading = ref(false)
const error = ref('')
const result = ref({ items: [], total: 0 })
const versionItems = ref([])
const versionGroups = computed(() => resourceVersionGroups(versionItems.value).filter(group => {
  const query = (filters.value.query || '').trim().toLocaleLowerCase()
  return (!query || `${group.title} ${group.priority_group} ${group.media_category} ${group.episodes}`
    .toLocaleLowerCase().includes(query))
    && (!filters.value.category || group.media_category === filters.value.category)
}))
const sites = computed(() => [{ value: '', title: '全部站点' },
  ...(result.value.sites || []).map(value => ({ value, title: value }))])
const categories = computed(() => [{ value: '', title: '全部类别' },
  ...(result.value.categories || []).map(value => ({ value, title: value }))])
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
  if (props.recordTab === 'versions') {
    try {
      const data = unwrapResponse(await props.api.get(`${props.pluginBase}/local-approval/versions`))
      if (current !== generation) return
      versionItems.value = data?.items || []
      result.value = { items: versionItems.value, total: versionItems.value.length }
    } catch (failure) {
      if (current === generation) error.value = failure?.message || '读取资源版本汇总失败'
    } finally {
      if (current === generation) {
        loading.value = false
        emit('loading-change', false)
      }
    }
    return
  }
  const query = new URLSearchParams({
    kind: props.recordTab,
    query: filters.value.query || '',
    site: filters.value.site || '',
    category: filters.value.category || '',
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
watch(() => [props.recordTab, filters.value.query, filters.value.site, filters.value.category, filters.value.status,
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
      <VSelect v-if="recordTab === 'requests'" v-model="filters.site" label="站点" :items="sites"
        item-title="title" item-value="value" density="comfortable" hide-details />
      <VSelect v-if="recordTab === 'requests'" v-model="filters.category" label="类别" :items="categories"
        item-title="title" item-value="value" density="comfortable" hide-details />
      <VSelect v-if="recordTab === 'requests'" v-model="filters.status" label="状态" :items="statusOptions"
        item-title="title" item-value="value" density="comfortable" hide-details />
    </div>
    <div v-if="loading && !rows.length" class="text-body-2 text-medium-emphasis">正在读取本机记录…</div>
    <div v-else-if="recordTab === 'versions' && !versionGroups.length" class="text-body-2 text-medium-emphasis">暂无可汇总的剧集资源</div>
    <div v-if="recordTab === 'versions'" class="version-summary">
      <p class="text-body-2 text-medium-emphasis">按剧集、季、规则组和档位汇总；缺集仅表示当前已记录集号范围内的断档。</p>
      <article v-for="group in versionGroups" :key="group.key" class="version-summary__group">
        <header>
          <strong>{{ group.title }} · S{{ String(group.season).padStart(2, '0') }}</strong>
          <span>{{ group.media_category }} · {{ group.priority_group }} · {{ group.priority_level ? `P${group.priority_level}` : '档位未知' }}</span>
        </header>
        <dl>
          <div><dt>已记录</dt><dd>{{ group.episodes || '无' }}</dd></div>
          <div><dt>已完成</dt><dd>{{ group.completed_episodes || '无' }}</dd></div>
          <div><dt>下载中</dt><dd>{{ group.active_episodes || '无' }}</dd></div>
          <div><dt>范围内缺集</dt><dd>{{ group.gaps || '无' }}</dd></div>
        </dl>
        <ul>
          <li v-for="record in group.records" :key="record.id">
            <span>{{ record.episodes?.map(value => `E${String(value).padStart(2, '0')}`).join(', ') || '集数待识别' }}</span>
            <span>{{ record.state === 'completed' ? '已完成' : '下载中' }} · {{ record.site_name || '站点未知' }} · {{ record.specs?.resolution || '规格未知' }}{{ record.specs?.effects ? ` ${record.specs.effects}` : '' }}</span>
          </li>
        </ul>
      </article>
    </div>
    <template v-if="recordTab === 'requests'">
    <div v-if="!rows.length" class="text-body-2 text-medium-emphasis">暂无匹配记录</div>
    <article v-for="row in rows" :key="row.request_id || row.id" class="local-approval__row">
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
    </article>
    <LocalApprovalPagination v-model="page" :total="result.total" @update:model-value="refresh" />
    </template>
  </section>
</template>

<style scoped>
.local-approval { display: grid; gap: 12px; min-inline-size: 0; }
.local-approval__filters { display: grid; grid-template-columns: minmax(0, 1fr) repeat(3, minmax(120px, 180px)); gap: 10px; }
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
.version-summary { display: grid; gap: 8px; }
.version-summary > p { margin: 0; }
.version-summary__group { border-block-end: 1px solid rgba(var(--v-border-color), var(--v-border-opacity)); padding-block: 12px; }
.version-summary__group header { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 12px; }
.version-summary__group header span, .version-summary__group li span:last-child { color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity)); }
.version-summary__group dl { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 8px; margin: 10px 0; }
.version-summary__group dl div { min-width: 0; }
.version-summary__group dt { color: rgba(var(--v-theme-on-surface), var(--v-medium-emphasis-opacity)); font-size: .8rem; }
.version-summary__group dd { margin: 2px 0 0; overflow-wrap: anywhere; }
.version-summary__group ul { list-style: none; padding: 0; margin: 0; }
.version-summary__group li { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 4px 12px; padding-block: 3px; }
@media (max-width: 600px) {
  .version-summary__group dl { grid-template-columns: repeat(2, minmax(0, 1fr)); }
}
</style>

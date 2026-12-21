import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
import test from 'node:test'
import {
  claimLinkSummary, episodeLabel, releaseDetails, requestMediaCategory, requestMediaSummaries,
  requestPriorityLevels, rejectionSummaries, rowsByMediaSummary, sharedRecordMediaSummaries, uniqueRequestRows,
} from '../src/sharedRecordDisplay.js'
import { normalizeSettings } from '../src/utils.js'

function file(episode = 1, extra = {}) {
  return {
    id: `file-${episode}`, path: `Show.S01E${episode}.mkv`, media_title: '凤起微月',
    media_type: 'tv', tmdb_id: 342129, season: 1, episodes: [episode],
    specs: { resolution: '2160p', effects: 'HDR', codec: 'H.265', source: 'WEB-DL', fps: 60, size: 1024 ** 3 },
    ...extra,
  }
}

test('single release puts episode before TMDB without a first-file label', () => {
  assert.equal(releaseDetails(file()),
    '凤起微月 · S01E01 · TMDB 342129 · 分辨率 2160p · 特效 HDR · 帧率 60 FPS · 大小 1.0 GB')
})

test('display rounds fractional frame rates without mutating the stored value', () => {
  const row = file(1, { specs: { ...file().specs, fps: 23.976 } })
  assert.equal(requestMediaSummaries({ files: [row] })[0],
    '凤起微月 · S01E01 · TMDB 342129 · 分辨率 2160p · 特效 HDR · 帧率 24 FPS · 大小 1.0 GB')
  assert.equal(row.specs.fps, 23.976)
  assert.match(requestMediaSummaries({ files: [file(1, { specs: { ...file().specs, fps: 59.94 } })] })[0],
    /帧率 60 FPS/)
})

test('both summaries have the same quality order and hide codec and source', async () => {
  const row = file()
  assert.equal(requestMediaSummaries({ files: [row] })[0],
    '凤起微月 · S01E01 · TMDB 342129 · 分辨率 2160p · 特效 HDR · 帧率 60 FPS · 大小 1.0 GB')
  assert.equal(sharedRecordMediaSummaries({ files: [row] })[0],
    '凤起微月 · S01E01 · TMDB 342129 · 分辨率 2160p · 特效 HDR · 帧率 60 FPS · 大小 1.0 GB')
  const source = await readFile(new URL('../src/components/SharedSettingsPanel.vue', import.meta.url), 'utf8')
  assert.match(source, /rowsByMediaSummary\([\s\S]*sharedRecordMediaSummaries, 'id'/)
  assert.match(source, /recordTab === 'records'[\s\S]*下载方筛选/)
  assert.match(source, /if \(props\.recordTab === 'records'\) params\.set\('owner'/)
  assert.match(source, /approval-search--requests \{ grid-template-columns: minmax\(0, 1fr\) repeat\(3,/)
  assert.match(source, /kind: props\.recordTab, query: activeFilter\.value\.query \|\| ''/)
})

test('shared torrent summary combines consecutive episodes and counts each physical file once', () => {
  const files = [4, 5, 6].map(episode => file(episode, {
    file_id: `physical-${episode}`,
    media_title: '新聊斋',
    specs: { ...file().specs, size: 500 * 1024 ** 2 },
  }))
  const summary = sharedRecordMediaSummaries({ files })[0]
  assert.match(summary, /新聊斋 · S01E04-06/)
  assert.match(summary, /大小 1.5 GB/)

  const repeatedPhysicalFile = files.map(item => ({
    ...item, file_id: 'same-physical-file', path: 'OneTorrent.S01E04-06.mkv',
  }))
  assert.match(sharedRecordMediaSummaries({ files: repeatedPhysicalFile })[0], /大小 500 MB/)
})

test('missing frame rate is inherited within one seed and file sizes are summed', () => {
  const files = [
    file(15, {
      media_title: '新聊斋', tmdb_id: 284200,
      specs: { ...file().specs, effects: 'SDR', fps: 25, size: 1.2 * 1024 ** 3 },
    }),
    file(16, {
      media_title: '新聊斋', tmdb_id: 284200,
      specs: { ...file().specs, effects: 'SDR', fps: null, size: 1.2 * 1024 ** 3 },
    }),
  ]

  const summaries = requestMediaSummaries({ files })
  assert.deepEqual(summaries, [
    '新聊斋 · S01E15-16 · TMDB 284200 · 分辨率 2160p · 特效 SDR · 帧率 25 FPS · 大小 2.4 GB',
  ])
  const rows = rowsByMediaSummary([{ request_id: 'request', files }], requestMediaSummaries, 'request_id')
  assert.deepEqual(rows.map(row => row.mediaSummaries[0]), summaries)
  assert.deepEqual(rows.map(row => row.displayKey), ['request'])
})

test('shared record summary explicitly marks an unavailable historical size', () => {
  const item = file(1, { specs: { resolution: '1080p', effects: 'SDR' } })
  assert.match(sharedRecordMediaSummaries({ files: [item] })[0], /特效 SDR · 大小 未知/)
})

test('record heading omits category and priority while details expose both after the site', async () => {
  const row = file(1, { media_category: '国产剧', priority_level: 2 })
  assert.doesNotMatch(releaseDetails(row), /命中 P2|国产剧/)
  assert(!releaseDetails(row).includes('国产剧'))
  assert.doesNotMatch(requestMediaSummaries({ files: [row] })[0], /命中 P2|国产剧/)
  assert(!requestMediaSummaries({ files: [row] })[0].includes('国产剧'))
  assert.equal(requestMediaCategory({ files: [row] }), '国产剧')
  assert.equal(requestPriorityLevels({ files: [row] }), 'P2')
  const source = await readFile(new URL('../src/components/SharedSettingsPanel.vue', import.meta.url), 'utf8')
  assert.match(source, /站点：\{\{ row\.site_name \|\| '-' \}\}<\/span>\s*<span v-if="requestMediaCategory\(row\)">媒体类别：/)
  assert.match(source, /requestMediaCategory\(row\)[\s\S]*requestPriorityLevels\(row\)/)
})

test('six physical files show real range and total size', () => {
  const files = Array.from({ length: 6 }, (_, index) => file(index + 1))
  const rows = requestMediaSummaries({ files })
  assert.equal(rows.length, 1)
  assert.match(rows[0], /^凤起微月 · S01E01-06 · TMDB 342129/)
  assert.match(rows[0], /大小 6.0 GB$/)
  assert(!rows[0].includes('首文件'))
})

test('five-file request shows the range and total once even with repeated file rows', () => {
  const files = Array.from({ length: 5 }, (_, index) => file(36 + index, {
    media_title: '走马上任', tmdb_id: 275297,
    specs: { ...file().specs, fps: index % 2 ? '' : null, size: 3543348019 },
  }))
  assert.deepEqual(requestMediaSummaries({ files: [...files, ...files] }), [
    '走马上任 · S01E36-40 · TMDB 275297 · 分辨率 2160p · 特效 HDR · 大小 16.5 GB',
  ])
})

test('same visible quality stays grouped when hidden category or priority metadata differs', () => {
  const files = [
    file(1, { media_category: '其他剧', priority_level: 6 }),
    file(2, { media_category: '剧集/其他剧', priority_level: 5 }),
  ]
  assert.deepEqual(requestMediaSummaries({ files }), [
    '凤起微月 · S01E01-02 · TMDB 342129 · 分辨率 2160p · 特效 HDR · 帧率 60 FPS · 大小 2.0 GB',
  ])
})

test('identical visible summaries do not repeat within a card', () => {
  const files = [file(1, { tmdb_id: null }), file(1, { tmdb_id: null, path: 'other.mkv' })]
  assert.equal(requestMediaSummaries({ files }).length, 1)
})

test('duplicate request IDs show the latest snapshot without hiding distinct requests', () => {
  const row = { request_id: 'same', title: '走马上任', updated: 1, phase: 'queued', task_id: 'a' }
  const latest = { ...row, updated: 2, phase: 'completed' }
  const other = { ...row, request_id: 'other', phase: 'rejected', task_id: 'b' }
  assert.deepEqual(uniqueRequestRows([row, other, latest, row]), [latest, other])
})

test('linked claims show first distinct ID and total only when multiple', () => {
  assert.equal(claimLinkSummary({ claim_links: ['first', 'b', 'c', 'd', 'e', 'b'] }), 'first 等5个')
  assert.equal(claimLinkSummary({ claim_links: ['first', 'first'] }), 'first')
  assert.equal(claimLinkSummary({}), '')
})

test('global settings hide fixed dedup policy controls and pause status polling while open', async () => {
  const source = await readFile(new URL('../src/components/ResourceFlowWorkbench.vue', import.meta.url), 'utf8')
  for (const label of [
    '排除已入队的同规格资源',
    '排除同一种子包内的同规格重复文件',
    '整包处理方式',
    '资源身份未确认时',
    '已有 2160p/4K 完成记录时排除低分辨率版本',
  ]) assert(!source.includes(label), `unexpected visible setting: ${label}`)
  assert.match(source, /!editorOpen\.value && !settingsDialog\.value/)
  assert.match(source, /global-settings__progress--idle/)
  assert.match(source, /v-model="channelDedupDraft\.priority_groups" :items="priorityGroupOptions"/)
  assert.match(source, /过滤优先级规则/)
  assert.match(source, /不显示优先级规则过滤记录/)
  assert(!source.includes('国产剧仅下载 4K 及以上'))
})

test('priority-filter visibility setting is sent only for local request records', async () => {
  const source = await readFile(new URL('../src/components/SharedSettingsPanel.vue', import.meta.url), 'utf8')
  assert.match(source, /hidePriorityFilterRecords: \{ type: Boolean, default: false \}/)
  assert.match(source, /props\.recordTab === 'requests' && props\.hidePriorityFilterRecords/)
  assert.match(source, /params\.set\('hide_priority', 'true'\)/)
  assert.match(source, /props\.hidePriorityFilterRecords\],/)
})

test('downloader filter is only rendered for shared download records', async () => {
  const source = await readFile(new URL('../src/components/SharedSettingsPanel.vue', import.meta.url), 'utf8')
  assert.match(source, /<VSelect v-if="recordTab === 'records'" v-model="activeFilter\.owner" label="下载方筛选"/)
  assert.match(source, /if \(props\.recordTab === 'records'\) params\.set\('owner', activeFilter\.value\.owner \|\| ''\)/)
})

test('shared approval record details include category and P tier but omit ignored-history alert', async () => {
  const source = await readFile(new URL('../src/components/SharedSettingsPanel.vue', import.meta.url), 'utf8')
  assert(source.includes('媒体类别：{{ requestMediaCategory(row) }}'))
  assert(source.includes('命中档位：{{ requestPriorityLevels(row) }}'))
  assert(!source.includes('state.history_sync?.ignored'))
  assert.match(source, /const showSharedWarning = message => showSharedNotice\(message\)/)
  assert.match(source, /const showSharedError = showSharedNotice/)
  assert.match(source, /!message\.includes\('不能回退已完成或已释放的占位'\)/)
})

test('timezone and subtitle grace defaults to two days and supports disabling', () => {
  assert.equal(normalizeSettings({}).recent_air_timezone_grace_days, 2)
  assert.equal(normalizeSettings({ recent_air_timezone_grace_days: 0 }).recent_air_timezone_grace_days, 0)
  assert.equal(normalizeSettings({ recent_air_timezone_grace_days: 99 }).recent_air_timezone_grace_days, 14)
})

test('episode ranges are sorted, unique, and do not invent missing episodes', () => {
  assert.equal(episodeLabel(file(1, { episodes: [9, 3, 2, 1, 5, 9, 6] })), 'S01E01-03,E05-06,E09')
})

test('one multi-episode physical file counts its size once', () => {
  const files = [file(1, { episodes: [1, 2] }), file(3)]
  assert.match(requestMediaSummaries({ files })[0], /S01E01-03.*大小 2.0 GB$/)
})

test('repeated physical path cannot inflate the total', () => {
  const files = [file(1), file(2, { path: file(1).path })]
  assert.match(requestMediaSummaries({ files })[0], /S01E01-02.*大小 1.0 GB$/)
})

test('known size survives a duplicate row with missing size', () => {
  const files = [
    file(1, { path: 'Show.S01E01.mkv', specs: { ...file().specs, size: 100 } }),
    file(2, { path: 'Show.S01E01.mkv', specs: { ...file().specs, size: null } }),
  ]
  assert.match(requestMediaSummaries({ files })[0], /大小 100 B$/)
})

test('conflicting sizes for the same path are not presented as a verified total', () => {
  const files = [file(1), file(2, { path: file(1).path, specs: { ...file().specs, size: 2 * 1024 ** 3 } })]
  assert.match(requestMediaSummaries({ files })[0], /大小 未知/)
})

test('a missing file size never passes off the first file size as the total', () => {
  for (const size of [null, undefined, 0, -1, NaN, Infinity, '123']) {
    const files = [file(1), file(2, { specs: { ...file().specs, size } })]
    assert.match(requestMediaSummaries({ files })[0], /大小 未知/)
  }
})

test('different quality files are shown separately', () => {
  for (const [key, value] of Object.entries({
    resolution: '1080p', effects: 'SDR', codec: 'H.264', source: 'BluRay', fps: 24,
  })) {
    const rows = requestMediaSummaries({ files: [file(1), file(2, { specs: { ...file().specs, [key]: value } })] })
    assert.equal(rows.length, 2, key)
    assert(rows.every(row => row.includes('大小 1.0 GB')))
  }
})

test('different seasons and media identities are never merged', () => {
  for (const extra of [{ season: 2 }, { tmdb_id: 999 }, { media_type: 'movie', episodes: [] }]) {
    assert.equal(requestMediaSummaries({ files: [file(1), file(2, extra)] }).length, 2)
  }
})

test('unidentified files are never combined into a guessed identity', () => {
  assert.equal(requestMediaSummaries({ files: [file(1, { tmdb_id: null }), file(2, { tmdb_id: null })] }).length, 2)
  assert.equal(episodeLabel({}), '季集待确认')
  assert.equal(episodeLabel({ media_type: 'movie' }), '电影')
})

test('missing Chinese title can use another file of the same verified media', () => {
  const rows = requestMediaSummaries({ files: [file(1, { media_title: '' }), file(2)] })
  assert.match(rows[0], /^凤起微月 · S01E01-02/)
})

test('shared request keeps the seed title only when no media summary is available', async () => {
  const source = await readFile(new URL('../src/components/SharedSettingsPanel.vue', import.meta.url), 'utf8')
  assert.doesNotMatch(source, /<strong v-if="row\.mediaSummaries\.length"[^>]*>\{\{ row\.title \}\}/)
  assert.match(source, /<strong v-else>\{\{ row\.title \}\}<\/strong>/)
  assert.match(source, /showSharedWarning\(state\.last_error\)/)
})

test('aggregation does not mutate API records', () => {
  const row = { files: [file(1), file(2)] }
  const before = structuredClone(row)
  requestMediaSummaries(row)
  assert.deepEqual(row, before)
})

test('same owner and duplicate reason collapse into one line without claim IDs', () => {
  const rows = rejectionSummaries({ rejected: Array.from({ length: 6 }, (_, index) => ({
    reason: '同规格已占位或已完成', owner: '设备B', state: 'completed', claim: `claim-${index}`,
  })) })
  assert.deepEqual(rows, ['命中记录：已完成 · 下载方：设备B'])
})

test('multiple owners are preserved in a single reason line', () => {
  assert.deepEqual(rejectionSummaries({ rejected: [
    { reason: '同规格已占位或已完成', owner: '设备B' },
    { reason: '同规格已占位或已完成', owner: '设备A' },
    { reason: '同规格已占位或已完成', owner: '设备B' },
  ] }), ['命中记录：已完成 · 下载方：设备B、设备A'])
})

test('in-progress conflicts are distinguished from completed downloads', () => {
  assert.deepEqual(rejectionSummaries({ rejected: [
    { reason: '同规格已占位或已完成', owner: '设备A', state: 'queued' },
    { reason: '同规格已占位或已完成', owner: '设备B', state: 'reserved' },
    { reason: '同规格已占位或已完成', owner: '设备C', state: 'completed' },
  ] }), ['命中记录：正在下载 · 下载方：设备A、设备B', '命中记录：已完成 · 下载方：设备C'])
})

test('filtered request distinguishes its own rejection from another downloader match', () => {
  assert.deepEqual(rejectionSummaries({ phase: 'rejected', rejected: [
    { reason: '同规格已占位或已完成', owner: '边城旧事', state: 'queued' },
  ] }), ['命中记录：正在下载 · 下载方：边城旧事'])
})

test('distinct non-duplicate rejection reasons remain visible', () => {
  assert.deepEqual(rejectionSummaries({ rejected: [
    { reason: '缺少分辨率' }, { reason: '身份不明' }, { reason: '缺少分辨率' },
  ] }), ['缺少分辨率', '身份不明'])
})

test('legacy filtered requests use their recorded error only when no file reason exists', () => {
  assert.deepEqual(rejectionSummaries({ phase: 'rejected', error: '规格数值无效', rejected: [{}] }),
    ['规格数值无效'])
  assert.deepEqual(rejectionSummaries({ phase: 'rejected', error: '规格数值无效', rejected: [{ reason: '身份不明' }] }),
    ['身份不明'])
  assert.deepEqual(rejectionSummaries({ phase: 'uncertain', error: '暂不可用' }), [])
})

test('empty legacy records remain displayable', () => {
  assert.deepEqual(requestMediaSummaries({}), [])
  assert.deepEqual(rejectionSummaries({}), [])
  assert.deepEqual(rejectionSummaries({ rejected: [{}] }), [])
})

test('released applications render their persisted reason while old records explain missing history', async () => {
  const source = await readFile(new URL('../src/components/SharedSettingsPanel.vue', import.meta.url), 'utf8')
  assert.match(source, /row\.phase === 'released'/)
  assert.match(source, /释放原因：\{\{ row\.release_reason/)
  assert.match(source, /旧版本记录未保存具体释放原因，无法追溯/)
})

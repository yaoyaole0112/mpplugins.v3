import { formatBytes } from './utils.js'

const specLabels = { resolution: '分辨率', effects: '特效', fps: '帧率', size: '大小' }
// Hidden specs still distinguish different versions when aggregating files.
const qualityKeys = ['resolution', 'effects', 'codec', 'source', 'fps']

function formatFrameRate(value) {
  const numeric = typeof value === 'number' ? value : Number.parseFloat(String(value))
  return Number.isFinite(numeric) ? `${Math.round(numeric)} FPS` : `${value} FPS`
}

export function episodeLabel(row) {
  if (row.media_type === 'movie') return '电影'
  if (!Number.isInteger(row.season)) return '季集待确认'
  const episodes = [...new Set((row.episodes || []).filter(Number.isInteger))].sort((a, b) => a - b)
  const groups = []
  for (const episode of episodes) {
    const last = groups.at(-1)
    if (last && episode === last[1] + 1) last[1] = episode
    else groups.push([episode, episode])
  }
  const pad = value => String(value).padStart(2, '0')
  return `S${pad(row.season)}${groups.map(([first, last]) =>
    `E${pad(first)}${first === last ? '' : `-${pad(last)}`}`).join(',')}`
}

export function releaseDetails(row, { omit = [], order, showUnknownSize = false } = {}) {
  const identity = [row.media_title, episodeLabel(row), row.tmdb_id ? `TMDB ${row.tmdb_id}` : '身份待确认']
  const specKeys = order || Object.keys(specLabels)
  const specs = specKeys.filter(key => !omit.includes(key)).flatMap(key => {
    const label = specLabels[key]
    const value = row.specs?.[key]
    if (value === undefined || value === null || value === '') {
      return key === 'size' && showUnknownSize ? ['大小 未知'] : []
    }
    return [`${label} ${key === 'size' ? formatBytes(value) : key === 'fps' ? formatFrameRate(value) : value}`]
  })
  return [...identity.filter(Boolean), ...specs].join(' · ')
}

function uniqueMediaValues(row, key, format = value => value) {
  const values = (row.files || []).map(file => file?.[key]).filter(value => value !== undefined && value !== null && value !== '')
  if (!values.length && row[key] !== undefined && row[key] !== null && row[key] !== '') values.push(row[key])
  return [...new Set(values.map(format))].filter(Boolean).join('、')
}

export function requestMediaCategory(row) {
  return [...new Set([
    ...uniqueMediaValues(row, 'media_category').split('、'),
    ...(row.media_categories || []),
  ].filter(Boolean))].join('、')
}

export function requestPriorityLevels(row) {
  return [...new Set([
    ...uniqueMediaValues(row, 'priority_level', value => Number.isInteger(value) ? `P${value}` : '').split('、'),
    ...(row.priority_levels || []).map(value => Number.isInteger(value) ? `P${value}` : ''),
  ].filter(Boolean))].join('、')
}

function mediaSummaries(row, { omit = [], order, showUnknownSize = false } = {}) {
  const groups = new Map()
  for (const [index, file] of (row.files || []).entries()) {
    const identity = file.tmdb_id || `${file.media_source || ''}:${file.media_id || `unknown-${index}`}`
    const key = JSON.stringify([file.media_type, identity, file.season])
    if (!groups.has(key)) groups.set(key, [])
    const matching = groups.get(key).find(group => qualityKeys.every(field => {
      const current = file.specs?.[field]
      const known = group.file.specs?.[field]
      return current === undefined || current === null || current === ''
        || known === undefined || known === null || known === '' || current === known
    }))
    const group = matching || { file: { ...file, specs: { ...file.specs } }, episodes: new Set(), sizes: new Map() }
    if (!matching) groups.get(key).push(group)
    for (const field of qualityKeys) {
      const value = file.specs?.[field]
      if (group.file.specs[field] === undefined || group.file.specs[field] === null || group.file.specs[field] === '') {
        if (value !== undefined && value !== null && value !== '') group.file.specs[field] = value
      }
    }
    for (const episode of file.episodes || []) group.episodes.add(episode)
    if (!group.file.media_title && file.media_title) group.file.media_title = file.media_title
    // A physical multi-episode file contributes its size once, not once per episode.
    const physicalFile = file.path || file.file_id || file.id || index
    const size = file.specs?.size
    const validSize = typeof size === 'number' && Number.isFinite(size) && size > 0
    if (!group.sizes.has(physicalFile)) group.sizes.set(physicalFile, { size: null, conflict: false })
    const physicalSize = group.sizes.get(physicalFile)
    if (validSize && !physicalSize.conflict) {
      if (physicalSize.size === null) physicalSize.size = size
      else if (physicalSize.size !== size) {
        physicalSize.size = null
        physicalSize.conflict = true
      }
    }
  }
  const summaries = [...groups.values()].flat().map(group => {
    const sizes = [...group.sizes.values()].map(item => item.size)
    const total = sizes.every(value => value !== null) ? sizes.reduce((sum, value) => sum + value, 0) : null
    const size = Number.isFinite(total) && total > 0 ? total : null
    return releaseDetails({
      ...group.file, episodes: [...group.episodes], specs: { ...group.file.specs, size },
    }, { omit, order, showUnknownSize })
  })
  return [...new Set(summaries)]
}

export function requestMediaSummaries(row) {
  return mediaSummaries(row, { showUnknownSize: true })
}

export function sharedRecordMediaSummaries(row) {
  return mediaSummaries({ files: row.files?.length ? row.files : [row] }, {
    showUnknownSize: true,
  })
}

export function rowsByMediaSummary(items, summarize, idField) {
  return items.flatMap(row => {
    const summaries = summarize(row)
    const id = row[idField] || 'record'
    if (summaries.length <= 1) {
      return [{ ...row, displayKey: id, mediaSummaries: summaries }]
    }
    return summaries.map((summary, index) => ({
      ...row, displayKey: `${id}:${index}`, mediaSummaries: [summary],
    }))
  })
}

export function uniqueRequestRows(items) {
  const requests = new Map()
  for (const row of items) {
    if (!row.request_id) continue
    const previous = requests.get(row.request_id)
    if (!previous || Number(row.updated || 0) > Number(previous.updated || 0)) {
      requests.set(row.request_id, row)
    }
  }
  return [...requests.values()]
}

export function claimLinkSummary(row) {
  const [first, ...rest] = new Set((row.claim_links || []).filter(Boolean))
  return first ? `${first}${rest.length ? ` 等${rest.length + 1}个` : ''}` : ''
}

export function rejectionSummaries(row) {
  const reasons = new Map()
  for (const item of row.rejected || []) {
    const reason = item.reason || ''
    const status = reason === '同规格已占位或已完成'
      ? ['reserved', 'queued'].includes(item.state) ? '命中记录：正在下载' : '命中记录：已完成'
      : ''
    if (!reason && !item.owner) continue
    const key = JSON.stringify([status, reason])
    if (!reasons.has(key)) reasons.set(key, { status, reason, owners: new Set() })
    if (item.owner) reasons.get(key).owners.add(item.owner)
  }
  const summaries = [...reasons.values()].map(({ status, reason, owners }) =>
    [status, owners.size ? `下载方：${[...owners].join('、')}` : '', reason && !status ? reason : '']
      .filter(Boolean).join(' · '))
  if (row.phase === 'rejected' && row.error && ![...reasons.values()].some(item => item.reason)) {
    summaries.push(row.error)
  }
  return summaries
}

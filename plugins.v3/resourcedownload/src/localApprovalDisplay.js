import { formatBytes } from './utils.js'

const specLabels = { resolution: '分辨率', effects: '特效', codec: '编码', source: '来源', fps: '帧率', size: '大小' }
const qualityKeys = Object.keys(specLabels).filter(key => key !== 'size')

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

export function releaseDetails(row, { omit = [], order } = {}) {
  const identity = [row.media_title, episodeLabel(row), row.tmdb_id ? `TMDB ${row.tmdb_id}` : '身份待确认']
  const specKeys = order || Object.keys(specLabels)
  const specs = specKeys.filter(key => !omit.includes(key)).flatMap(key => {
    const label = specLabels[key]
    const value = row.specs?.[key]
    if (value === undefined || value === null || value === '') return []
    return [`${label} ${key === 'size' ? formatBytes(value) : key === 'fps' ? `${value} FPS` : value}`]
  })
  return [...identity.filter(Boolean), ...specs].join(' · ')
}

function uniqueMediaValues(row, key, format = value => value) {
  const values = (row.files || []).map(file => file?.[key]).filter(value => value !== undefined && value !== null && value !== '')
  if (!values.length && row[key] !== undefined && row[key] !== null && row[key] !== '') values.push(row[key])
  return [...new Set(values.map(format))].filter(Boolean).join('、')
}

export function requestMediaCategory(row) {
  return uniqueMediaValues(row, 'media_category')
}

export function requestPriorityLevels(row) {
  return uniqueMediaValues(row, 'priority_level', value => Number.isInteger(value) ? `P${value}` : '')
}

export function requestError(row) {
  const error = row.error || ''
  const releaseReason = row.release_reason || ''
  if (!releaseReason || !error.startsWith(releaseReason)) return error
  return error.slice(releaseReason.length).replace(/^[;；,，\s]+/, '')
}

export function requestMediaSummaries(row) {
  const groups = new Map()
  for (const [index, file] of (row.files || []).entries()) {
    const key = JSON.stringify([
      file.media_type, file.tmdb_id || `unknown-${index}`, file.season,
      ...qualityKeys.map(field => file.specs?.[field] === '' ? null : file.specs?.[field] ?? null),
    ])
    if (!groups.has(key)) groups.set(key, { file, episodes: new Set(), sizes: new Map() })
    const group = groups.get(key)
    for (const episode of file.episodes || []) group.episodes.add(episode)
    if (!group.file.media_title && file.media_title) group.file = file
    // A physical multi-episode file contributes its size once, not once per episode.
    const physicalFile = file.path || file.id || index
    const size = file.specs?.size
    const validSize = typeof size === 'number' && Number.isFinite(size) && size > 0
    const previous = group.sizes.get(physicalFile)
    if (!group.sizes.has(physicalFile)) group.sizes.set(physicalFile, validSize ? size : null)
    else if (previous !== size) group.sizes.set(physicalFile, null)
  }
  const summaries = [...groups.values()].map(group => {
    const sizes = [...group.sizes.values()]
    const total = sizes.every(value => value !== null) ? sizes.reduce((sum, value) => sum + value, 0) : null
    const size = Number.isFinite(total) && total > 0 ? total : null
    return releaseDetails({
      ...group.file, episodes: [...group.episodes], specs: { ...group.file.specs, size },
    }, { omit: ['codec', 'source'] })
  })
  return [...new Set(summaries)]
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
    if (!reason) continue
    const key = JSON.stringify([status, reason])
    if (!reasons.has(key)) reasons.set(key, { status, reason })
  }
  const summaries = [...reasons.values()].map(({ status, reason }) =>
    [status, reason && !status ? reason : '']
      .filter(Boolean).join(' · '))
  if (row.phase === 'rejected' && row.error && ![...reasons.values()].some(item => item.reason)) {
    summaries.push(row.error)
  }
  return summaries
}

export function resourceVersionGroups(items) {
  const groups = new Map()
  for (const row of items || []) {
    if (row.media_type !== 'tv' || !Number.isInteger(row.season)
        || !['reserved', 'queued', 'adding', 'awaiting_start', 'completed'].includes(row.state)) continue
    const key = JSON.stringify([
      row.media_source, row.media_id || row.tmdb_id, row.season,
      row.priority_group || '未归组', row.priority_order ?? 'unknown',
    ])
    if (!groups.has(key)) {
      groups.set(key, {
        key, title: row.media_title || row.title || '未知剧集',
        media_category: row.media_category || '类别未知',
        season: row.season, priority_group: row.priority_group || '未归组',
        priority_level: Number.isInteger(row.priority_level) ? row.priority_level : null,
        episodes: new Set(), active: new Set(), completed: new Set(), records: [],
      })
    }
    const group = groups.get(key)
    group.records.push(row)
    for (const episode of row.episodes || []) {
      if (!Number.isInteger(episode)) continue
      group.episodes.add(episode)
      if (['reserved', 'queued', 'adding', 'awaiting_start'].includes(row.state)) group.active.add(episode)
      if (row.state === 'completed') group.completed.add(episode)
    }
  }
  return [...groups.values()].map(group => {
    const episodes = [...group.episodes].sort((a, b) => a - b)
    const highest = episodes.at(-1) || 0
    const gaps = Array.from({ length: highest }, (_, index) => index + 1)
      .filter(episode => !group.episodes.has(episode))
    const ranges = values => {
      const sorted = [...values].sort((a, b) => a - b)
      const parts = []
      for (const value of sorted) {
        const last = parts.at(-1)
        if (last && value === last[1] + 1) last[1] = value
        else parts.push([value, value])
      }
      return parts.map(([first, last]) => first === last ? `${first}` : `${first}-${last}`).join(', ')
    }
    return {
      ...group,
      episodes: ranges(episodes),
      active_episodes: ranges(group.active),
      completed_episodes: ranges(group.completed),
      gaps: ranges(gaps),
      latest_episode: highest,
      records: group.records.sort((a, b) => Number(b.updated || 0) - Number(a.updated || 0)),
    }
  }).sort((a, b) => a.title.localeCompare(b.title, 'zh-CN')
    || a.season - b.season || (b.priority_level || 0) - (a.priority_level || 0))
}

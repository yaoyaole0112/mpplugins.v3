<script setup>
import { computed, onMounted, onUnmounted, reactive, ref, watch } from 'vue'
import './mobile-layout.css'
import { useMobilePage } from './useMobilePage'

const props = defineProps({ api: { type: Object, default: () => ({}) }, pluginId: { type: String, default: 'Ed2kFolderWatcher' } })
const emit = defineEmits(['close'])
const panelRoot = ref(null)
useMobilePage(panelRoot)
const busy = ref(false)
const saving = ref(false)
const loaded = ref(false)
const error = ref('')
const notice = ref('')
const confirmation = ref('')
let confirmationResolver
const settings = reactive({ movie_series_parallel: true, telegram_mode: 'user', telegram_aggregate_window: 600, telegram_forward_delay: 0, orphan_telegram_forward_delay: 0, ordinary_upload_telegram_enabled: false, instant_upload_telegram_enabled: false, ordinary_upload_telegram_targets: '', ordinary_upload_telegram_thread_id: '', retry_limit: 3, cloud_enabled: false, cloud_scan_enabled: false, cloud_storage: '115网盘Plus', cloud_folder: '', cloud_recursive: true, cloud_cron: '*/10 * * * *', cloud_read_timeout: 300, cloud_monitor_enabled: false, cloud_life_source: 'shared', local_upload_enabled: false, local_upload_mode: 'mp', local_upload_folder: '', local_upload_target: '', local_upload_rate: 8, local_upload_delete_source: false, local_upload_delete_cloud_copy: false, local_delete_source: false, cloud_delete_source: false, cloud_delete_enabled: false })
const cloud = reactive({ storages: [], folders: [], browsing: '', scanning: false, pending: 0, file: '', bytes_read: 0, size: 0, error: '' })
const account = reactive({ api_id: '', api_hash: '', phone: '', code: '', password: '' })
const auth = reactive({ logged_in: false, pending: false, password_required: false, api_hash_configured: false, expires_in: 0, retry_in: 0 })
let timer
const base = computed(() => `plugin/${props.pluginId}`)
const disabled = computed(() => busy.value || saving.value || !loaded.value)
const configFields = ['enabled', 'movie_series_parallel', 'folder', 'include_subdirectories', 'monitor_enabled', 'output_enabled', 'output', 'extensions', 'min_age', 'min_file_size_gb', 'retry_limit', 'local_delete_source', 'local_upload_delete_source', 'local_upload_delete_cloud_copy', 'delete_small_files', 'cloud_delete_source', 'cloud_delete_enabled', 'scan_enabled', 'cron', 'telegram_enabled', 'telegram_mode', 'telegram_chat_id', 'telegram_thread_id', 'telegram_aggregate', 'telegram_aggregate_window', 'telegram_forward_delay', 'ordinary_upload_telegram_enabled', 'instant_upload_telegram_enabled', 'ordinary_upload_telegram_targets', 'ordinary_upload_telegram_thread_id', 'orphan_telegram_forward_delay', 'cloud_enabled', 'cloud_scan_enabled', 'cloud_storage', 'cloud_folder', 'cloud_cron', 'cloud_read_timeout', 'cloud_monitor_enabled', 'cloud_life_source', 'local_upload_enabled', 'local_upload_mode', 'local_upload_folder', 'local_upload_target', 'local_upload_rate']
const textFields = [{ key: 'extensions', label: '处理文件扩展名', hint: '仅处理填写的扩展名；留空不按扩展名筛选，例如 mkv,mp4' }, { key: 'min_file_size_gb', label: '生成链接最小文件大小（GB）', type: 'number', step: 'any', placeholder: '例如0.5、1、1.5（GB）', hint: '小于此值不生成、不转发；留空或0不限，单位GB。' }]
watch([() => settings.cloud_delete_source, () => settings.local_upload_delete_cloud_copy], () => {
  settings.cloud_delete_enabled = settings.cloud_delete_source || settings.local_upload_delete_cloud_copy
})
watch(() => settings.cloud_storage, () => {
  if (settings.cloud_storage !== '115网盘Plus') {
    settings.cloud_delete_enabled = false
    settings.cloud_delete_source = false
    settings.local_upload_delete_cloud_copy = false
  }
})
watch(() => settings.local_upload_mode, () => {
  if (settings.local_upload_mode !== 'direct') settings.local_upload_delete_cloud_copy = false
})

function unpack(response) {
  const result = response?.success === undefined && response?.data?.success !== undefined ? response.data : response
  if (result?.success === false) throw new Error(result.message || '请求失败')
  return result?.success !== undefined ? result.data : result?.data ?? result
}
async function request(path, body) {
  const result = unpack(body === undefined ? await props.api.get(`${base.value}/${path}`) : await props.api.post(`${base.value}/${path}`, body))
  return result || {}
}
function askConfirmation(message) {
  confirmation.value = message
  return new Promise(resolve => { confirmationResolver = resolve })
}
function settleConfirmation(accepted) {
  const resolve = confirmationResolver
  confirmationResolver = undefined
  confirmation.value = ''
  resolve?.(accepted)
}
async function work(callback) {
  if (busy.value) return
  busy.value = true
  error.value = notice.value = ''
  try { await callback() } catch (failure) { error.value = failure?.message || '请求失败，请稍后重试' } finally { busy.value = false }
}
function applyAuth(result) {
  Object.assign(auth, result)
  if (result.api_id !== undefined) account.api_id = String(result.api_id || '')
}
function applySettings(result) {
  if (!result.ok) throw new Error(result.message || '读取或保存设置失败')
  Object.assign(settings, result.settings)
  settings.telegram_mode = 'user'
}
async function refreshAuth() {
  const result = await request('telegram/status')
  applyAuth(result)
  if (!result.ok) throw new Error(result.message || '状态查询失败')
}
async function refreshCloud() {
  const result = await request('cloud/status')
  if (!result.ok) throw new Error(result.message || '网盘状态读取失败')
  Object.assign(cloud, result)
}
function cloudRoots() {
  return [...new Set(String(settings.cloud_folder || '').split(/[\r\n,]+/).map(path => path.trim()).filter(Boolean))]
}
function addCloudRoot() {
  settings.cloud_folder = [...new Set([...cloudRoots(), cloud.browsing])].join(',')
}
async function browseCloud(path = cloudRoots()[0] || '/') {
  await work(async () => {
    const result = await request('cloud/browse', { storage: settings.cloud_storage, path })
    if (!result.ok) throw new Error(result.message || '目录读取失败')
    cloud.folders = result.folders
    cloud.browsing = result.path
  })
}
async function runCloud() {
  if (!await askConfirmation(`将按已保存的全部网盘目录增量读取完整文件内容，会消耗下载流量。${settings.cloud_delete_source && settings.cloud_delete_enabled ? '符合条件的文件在输出成功后可能删除。' : ''}确定继续？`)) return
  await work(async () => {
    const result = await request('cloud/run', {})
    if (!result.ok) throw new Error(result.message || '网盘扫描失败')
    notice.value = result.message
    await refreshCloud()
  })
}
async function runLocal() {
  if ((settings.local_delete_source || settings.delete_small_files) &&
      !await askConfirmation('当前启用了本地删源设置。本次只扫描已保存的本地监控目录；符合条件的文件可能在生成或补发后删除，低于阈值的文件也可能直接删除。确定继续？')) return
  await work(async () => {
    const result = await request('local/run', {})
    if (!result.ok) throw new Error(result.message || '本地扫描失败')
    notice.value = result.message
  })
}
async function runUpload() {
  const scope = settings.local_upload_mode === 'mp' ? '仅补扫已有MP上传成功回执的文件；未上传文件不计算，不主动整理。' : '将扫描已保存的本地计算上传目录，调用115上传；慢速普通上传进入独立队列。'
  if (!await askConfirmation(`${scope}${settings.local_upload_delete_source ? '输出成功后删除本地源文件。' : ''}${settings.local_upload_delete_cloud_copy ? '输出成功后按115授权删除网盘副本。' : ''}确定继续？`)) return
  await work(async () => {
    const result = await request('local-upload/run', {})
    if (!result.ok) throw new Error(result.message || '本地计算上传扫描失败')
    notice.value = result.message
  })
}
async function saveSettings() {
  if (typeof settings.include_subdirectories !== 'boolean') { error.value = '原本地与网盘子目录设置不一致，请先明确选择是否包含子目录，再保存'; return }
  error.value = notice.value = ''
  if (saving.value) return
  saving.value = true
  error.value = notice.value = ''
  try {
    const values = Object.fromEntries(configFields.map(key => [key, settings[key] ?? '']))
    values.cloud_delete_enabled = settings.cloud_delete_source || settings.local_upload_delete_cloud_copy
    const result = await request('settings', values)
    applySettings(result)
    notice.value = result.message
  } catch (failure) {
    error.value = failure?.message || '保存设置失败，请稍后重试'
  } finally {
    saving.value = false
  }
}
async function accountAction(operation, values = {}) {
  await work(async () => {
    try {
      const result = await request('telegram/action', { operation, values })
      applyAuth(result)
      if (!result.ok) throw new Error(result.message || '账号操作失败')
      notice.value = result.message
      if (result.logged_in || operation === 'logout' || operation === 'cancel') {
        account.phone = account.code = account.password = ''
      }
    } finally {
      account.code = account.password = ''
      if (operation === 'save') account.api_hash = ''
    }
  })
}
async function logout() {
  if (await askConfirmation('确定退出本插件的 Telegram 会话？这会撤销本插件授权，不会退出你手机上的账号。')) await accountAction('logout')
}
onMounted(() => {
  work(async () => {
    applySettings(await request('settings'))
    loaded.value = true
  }).then(async () => {
    try { await refreshAuth() } catch (failure) { error.value = failure?.message || 'Telegram 状态读取失败' }
    try { await refreshCloud() } catch (failure) { error.value = failure?.message || '网盘状态读取失败' }
  })
  timer = setInterval(() => {
    auth.retry_in = Math.max(0, (auth.retry_in || 0) - 1)
    if (auth.pending) {
      auth.expires_in = Math.max(0, (auth.expires_in || 0) - 1)
      if (!auth.expires_in) { auth.pending = auth.password_required = false; account.code = account.password = ''; notice.value = '登录流程已过期，请重新发送验证码' }
    }
  }, 1000)
  cloudTimer = setInterval(() => { if (!busy.value && loaded.value) refreshCloud().catch(() => {}) }, 5000)
})
let cloudTimer
onUnmounted(() => {
  settleConfirmation(false)
  clearInterval(timer)
  clearInterval(cloudTimer)
  account.api_hash = account.phone = account.code = account.password = ''
})
</script>

<template>
  <section ref="panelRoot" class="ed2k-panel ed2k-mobile-page" :aria-busy="busy">
    <header class="ed2k-header">
      <div><h2>自动生成ED2K链接</h2><p>实时目录监控 · 增量生成 · Telegram 自动发送</p></div>
      <div class="header-actions">
        <button type="button" :disabled="saving || !loaded" @click="saveSettings">{{ saving ? '正在保存…' : '保存插件设置' }}</button>
        <button type="button" class="secondary" @click="emit('close')">关闭</button>
      </div>
    </header>
    <div v-if="error" role="alert" class="message error">{{ error }}</div>
    <div v-if="notice" role="status" class="message success">{{ notice }}</div>
    <div v-if="confirmation" class="confirm-backdrop" role="presentation" @click.self="settleConfirmation(false)">
      <section class="confirm-dialog" role="alertdialog" aria-modal="true" aria-labelledby="confirm-title">
        <h3 id="confirm-title">请确认操作</h3>
        <p>{{ confirmation }}</p>
        <div class="actions"><button type="button" class="secondary" @click="settleConfirmation(false)">取消</button><button type="button" @click="settleConfirmation(true)">确认继续</button></div>
      </section>
    </div>
    <p v-if="!loaded">正在加载设置…</p>

    <article class="card" data-testid="common-settings">
      <h3>通用设置</h3>
      <div class="switches"><label class="switch"><input v-model="settings.enabled" type="checkbox" :disabled="disabled">启用插件</label><label class="switch"><input v-model="settings.output_enabled" type="checkbox" :disabled="disabled">生成本地 TXT</label><label class="switch"><input v-model="settings.include_subdirectories" :indeterminate="settings.include_subdirectories === null" type="checkbox" :disabled="disabled">包含子目录</label><label class="switch"><input v-model="settings.movie_series_parallel" type="checkbox" :disabled="disabled">电影/剧集两路并发</label></div>
      <p v-if="settings.include_subdirectories === null" class="warning">本地与网盘的子目录设置不一致，请选择后保存。</p>
      <div class="fields"><label v-for="field in textFields" :key="field.key">{{ field.label }}<input v-model="settings[field.key]" :type="field.type || 'text'" :step="field.step" :min="field.type === 'number' ? 0 : undefined" :placeholder="field.placeholder" :disabled="disabled"><small>{{ field.hint }}</small></label></div>
      <div class="fields"><label>失败后自动重试次数<input v-model.number="settings.retry_limit" type="number" min="0" max="10" step="1" :disabled="disabled"><small>0 表示不自动重试；最多10次，不含首次处理。可用增量补扫手动重试。</small></label><label>文件稳定等待秒数<input v-model="settings.min_age" type="number" min="0" :disabled="disabled"><small>文件停止变化后等待时间，请监控完成目录。</small></label></div>
      <div class="fields"><label>TXT 输出路径<input v-model="settings.output" :disabled="disabled || !settings.output_enabled" placeholder="留空自动选择 ed2k.txt 路径"><small>本地与网盘链接合并输出；留空自动选择路径。关闭后不删除已有文件。</small></label></div>
      <p>本地与网盘共用计算位：{{ settings.movie_series_parallel ? '电影与剧集最多两路，同类仍单路。' : '所有文件单路计算。' }}</p>
    </article>

    <article class="card" data-testid="local-upload">
      <h3>本地计算，上传115</h3>
      <div class="switches"><label class="switch"><input v-model="settings.local_upload_enabled" type="checkbox" :disabled="disabled">启用本地计算上传115</label><label class="switch"><input v-model="settings.local_upload_delete_source" type="checkbox" :disabled="disabled || !settings.local_upload_enabled">输出成功后删除本地源文件</label><label v-if="settings.local_upload_mode === 'direct'" class="switch"><input v-model="settings.local_upload_delete_cloud_copy" type="checkbox" :disabled="disabled || !settings.local_upload_enabled">网盘副本删除</label></div>
      <div class="fields">
        <label>上传方式<select v-model="settings.local_upload_mode" :disabled="disabled || !settings.local_upload_enabled"><option value="mp">使用现有MP整理上传（复制）</option><option value="direct">调用115插件直接上传（不整理）</option><option value="clouddrive">调用CloudDrive2插件直接上传（不整理）</option></select><small>{{ settings.local_upload_mode === 'mp' ? '本地文件稳定后即并行预计算ED2K与SHA1；MP成功回执且网盘大小、SHA1核验通过后才输出、转发。' : '先计算本地ED2K与SHA1；网盘完成上传且大小与SHA1一致后才输出、转发。' }}</small></label>
        <label v-if="settings.local_upload_mode !== 'mp'">直传速度上限（MiB/s）<input v-model.number="settings.local_upload_rate" type="number" min="0" max="128" step="1" :disabled="disabled || !settings.local_upload_enabled"><small>默认8，0不限速；保持单文件上传，不影响MP整理。CloudDrive2模式限制MP→CD2速度，CD2→网盘速度在CD2设置。</small></label>
        <label>本地计算上传目录<input v-model="settings.local_upload_folder" class="monitor-roots" :disabled="disabled || !settings.local_upload_enabled" placeholder="/downloads/complete"><small>{{ settings.local_upload_mode === 'mp' ? '填写MP本地资源目录，多个用英文逗号分隔；监控新增或变更文件并预计算，MP回执后核验。' : '多个用英文逗号分隔；自动监控新增文件，每10分钟补漏。' }}沿用通用过滤与子目录设置。</small></label>
        <label v-if="settings.local_upload_mode === 'direct'">115上传目标目录<input v-model="settings.local_upload_target" :disabled="disabled || !settings.local_upload_enabled" placeholder="/影视资源/本地上传"><small>保留本地根目录内相对结构；缺少目录由115插件创建，同名异内容不覆盖。</small></label>
        <label v-if="settings.local_upload_mode === 'clouddrive'">CloudDrive2上传目标目录<input v-model="settings.local_upload_target" :disabled="disabled || !settings.local_upload_enabled" placeholder="/115挂载点名称/影视资源/本地上传"><small>填写CD2中115挂载点下的完整路径，包含实际挂载点名称，不是NAS本地路径；保留相对目录结构。</small></label>
      </div>
      <p v-if="settings.local_upload_mode === 'mp'" class="warning">MP按原有目录监控规则整理并复制上传；本插件监控此处配置的本地目录，在文件稳定后提前并行计算ED2K与SHA1，但不发起MP整理或115上传。收到MP成功回执并通过网盘大小与SHA1核验后，才输出、转发或删源。MP整理失败会保留计算结果和本地文件并标记等待重新整理；后续整理成功后自动接续。</p>
      <p v-if="settings.local_upload_mode === 'direct'">计算与普通上传分离：慢速大文件占用独立上传通道，后续文件仍可继续计算及检查秒传。</p>
      <p v-if="settings.local_upload_mode === 'clouddrive'">复用已登录的CloudDrive2插件及其上传模式，无需NAS挂载；MP与CD2会传输文件数据，CD2可能使用磁盘缓存。等待云端完成与SHA1核验；缺少SHA1时保留本地文件、不转发。暂不识别秒传类型、不触发FUCK孤本、不删除网盘副本，不保证115云下载秒下。</p>
      <div v-if="settings.local_upload_mode !== 'mp'" class="actions"><button type="button" class="secondary" :disabled="disabled || !settings.enabled || !settings.local_upload_enabled" @click="runUpload">立即本地计算／上传／补发</button></div>
    </article>

    <article class="card" data-testid="local-source">
      <h3>本地监控</h3>
      <div class="switches"><label class="switch"><input v-model="settings.monitor_enabled" type="checkbox" :disabled="disabled">实时监控文件</label><label class="switch"><input v-model="settings.scan_enabled" type="checkbox" :disabled="disabled">本地定时增量补扫</label><label class="switch"><input v-model="settings.local_delete_source" type="checkbox" :disabled="disabled">输出成功后删除本地源文件</label></div>
      <div class="fields"><label>本地监控目录<input v-model="settings.folder" class="monitor-roots" :disabled="disabled" placeholder="/media/movies,/media/tv"><small>容器内绝对路径，多个用英文逗号分隔，最多32个。</small></label><label>本地补扫计划<input v-model="settings.cron" :disabled="disabled || !settings.scan_enabled" placeholder="*/10 * * * *"><small>默认关闭，用于补漏。</small></label></div>
      <label class="switch"><input v-model="settings.delete_small_files" type="checkbox" :disabled="disabled">低于阈值文件自动删源</label>
      <p class="warning" v-if="settings.delete_small_files">低于阈值的非空本地文件会在稳定等待后直接删除，不生成、不转发，且不可恢复；空文件和网盘文件不处理。</p>
      <div class="actions"><button type="button" class="secondary" :disabled="disabled || !settings.enabled" @click="runLocal">立即本地增量扫描／补发</button></div>
    </article>

    <article class="card" data-testid="cloud-source">
      <h3>网盘监控</h3>
      <p>无需挂载网盘；通过存储插件分块读取，不保存完整临时文件。并发遵循通用设置，CloudDrive监控不删源。</p>
      <div class="switches"><label class="switch"><input v-model="settings.cloud_enabled" type="checkbox" :disabled="disabled" @change="settings.cloud_enabled || (settings.cloud_delete_source = false)">启用网盘增量生成</label><label class="switch"><input v-model="settings.cloud_monitor_enabled" type="checkbox" :disabled="disabled || settings.cloud_storage !== '115网盘Plus'">115生活事件监控（近实时）</label><label class="switch"><input v-model="settings.cloud_scan_enabled" type="checkbox" :disabled="disabled">网盘定时增量补扫</label><label class="switch"><input v-model="settings.cloud_delete_source" type="checkbox" :disabled="disabled || !settings.cloud_enabled || settings.cloud_storage !== '115网盘Plus'">输出成功后删除网盘源文件</label></div>
      <p v-if="settings.cloud_delete_source" class="warning">开启后将使用当前115账号，并把授权限定在已配置监控目录和子目录范围；关闭此开关即撤销删源授权。CloudDrive监控不提供删源。</p>
      <div class="fields"><label>网盘存储<select v-model="settings.cloud_storage" :disabled="disabled" @change="cloud.folders = []; cloud.browsing = ''; if (settings.cloud_storage !== '115网盘Plus') { settings.cloud_monitor_enabled = false; settings.cloud_delete_enabled = false; settings.cloud_delete_source = false; settings.local_upload_delete_cloud_copy = false }"><option value="115网盘Plus">115网盘Plus</option><option value="CloudDrive储存">CloudDrive储存</option></select><small>已配置：{{ cloud.storages.map(item => item.name).join('、') || '未检测到支持的存储' }}</small></label><label>网盘监控目录<input v-model="settings.cloud_folder" class="monitor-roots" :disabled="disabled" placeholder="/电影,/电视剧"><small>同一存储内的绝对路径，多个用英文逗号分隔，最多32个。</small></label><label>网盘补扫计划<input v-model.trim="settings.cloud_cron" :disabled="disabled || !settings.cloud_scan_enabled" placeholder="*/10 * * * *"><small>开启定时补扫后生效，默认每10分钟。</small></label><label>网盘读取超时（秒）<input v-model="settings.cloud_read_timeout" type="number" min="30" max="1800" :disabled="disabled"><small>单次网络读取等待上限，默认300秒。</small></label><label v-if="settings.cloud_monitor_enabled">115生活事件来源<select v-model="settings.cloud_life_source" :disabled="disabled"><option value="shared">复用115插件监听（不额外请求生活接口）</option><option value="direct">独立轮询（每分钟一次生活接口）</option></select><small>复用模式需115插件监听和账号一致。</small></label></div>
      <p v-if="settings.cloud_monitor_enabled">只将事件对应且位于监控目录内的单个文件加入队列，不扫描或补算目录中的已有文件；每个事件最多复查10次。</p>
      <div class="actions"><button type="button" class="secondary" :disabled="disabled" @click="browseCloud()">浏览网盘目录</button><button type="button" class="secondary" :disabled="disabled || !settings.enabled || !settings.cloud_enabled" @click="runCloud">立即网盘增量扫描／补发</button><button type="button" class="secondary" :disabled="disabled" @click="work(refreshCloud)">刷新网盘进度</button></div>
      <div v-if="cloud.browsing" class="cloud-browser"><p>当前浏览：{{ cloud.browsing }}</p><div class="actions"><button type="button" class="secondary" :disabled="disabled" @click="browseCloud(cloud.browsing.split('/').slice(0, -1).join('/') || '/')">上一级</button><button type="button" :disabled="disabled" @click="addCloudRoot">添加此目录</button></div><div class="cloud-folders"><button v-for="folder in cloud.folders" :key="folder.path" type="button" class="secondary" :disabled="disabled" @click="browseCloud(folder.path)">{{ folder.name }}</button><small v-if="!cloud.folders.length">此目录下没有子目录。</small></div></div>
      <p v-if="cloud.error" class="warning">{{ cloud.error }}</p>
      <p v-if="cloud.retry_at" class="warning">失败任务下次允许重试：{{ new Date(cloud.retry_at * 1000).toLocaleString() }}；连续失败按 5、10、20…分钟退避，最长一小时。</p>
      <p v-if="cloud.life_enabled">生活事件已启用 · {{ cloud.life_source === 'shared' ? '复用115插件' : '独立轮询' }} · 已排队 {{ cloud.life_events || 0 }} 个新增文件<span v-if="cloud.life_last_poll"> · 最近检查 {{ new Date(cloud.life_last_poll * 1000).toLocaleString() }}</span></p>
      <p v-if="cloud.life_error" class="warning">{{ cloud.life_error }}</p>
      <p v-if="cloud.life_source === 'shared' && cloud.life_source_latest">复用事件库最新事件：{{ new Date(cloud.life_source_latest * 1000).toLocaleString() }}</p>
      <p v-if="cloud.life_source_notice" class="warning">{{ cloud.life_source_notice }}</p>
      <p v-if="cloud.life_retry_at" class="warning">生活事件下次允许检查：{{ new Date(cloud.life_retry_at * 1000).toLocaleString() }}；失败时自动退避，不持续请求。</p>
      <p v-if="cloud.life_truncated" class="warning">{{ cloud.life_source === 'shared' ? '本批读取64条新增事件，下轮按游标继续读取；不额外请求115。批量事件可能延迟，请保留定时兜底。' : '本次生活事件达到64条上限，可能遗漏更早事件；请保留定时兜底，必要时手动补扫。' }}</p>
      <small>网盘共用通用设置和转发设置。修改后点击右上角保存；关闭定时补扫不影响已排队任务。</small>
    </article>

    <article class="card">
      <h3>ED2K链接自动转发</h3>
      <div class="switches telegram-switches"><label class="switch"><input v-model="settings.telegram_enabled" type="checkbox" :disabled="disabled">发送 ED2K 链接到 Telegram</label><label class="switch"><input v-model="settings.telegram_aggregate" type="checkbox" :disabled="disabled || !settings.telegram_enabled">聚合转发</label></div>
      <small>同剧名同季数合并为一条消息。</small>
      <div class="fields telegram-wait-fields">
        <label v-if="settings.telegram_aggregate">聚合转发延迟等待秒数<input v-model.number="settings.telegram_aggregate_window" type="number" min="0" max="3600" :disabled="disabled"><small>同剧同季新增文件重置等待；到期先发已完成链接，剩余后续补发，默认600秒。</small></label>
        <label>链接延迟转发秒数<input v-model.number="settings.telegram_forward_delay" type="number" min="0" max="86400" :disabled="disabled"><small>仅延迟本卡片的常规链接发送；聚合等待可能延长实际时间。孤本延迟请在下方单独设置。</small></label>
      </div>
      <!-- <select v-model="settings.telegram_mode"><option value="bot">Bot Token（机器人）</option></select> -->
      <!-- <label>发送机器人 Token<input v-model="settings.telegram_token" type="password" autocomplete="new-password"></label> -->
      <div class="fields telegram-targets"><label>接收目标（支持多个）<textarea v-model="settings.telegram_chat_id" :disabled="disabled" rows="1" placeholder="@接收机器人, @频道用户名, -1001234567890" /><small>支持用户名、Chat ID或 t.me 链接，最多50个；逗号、分号或换行分隔。</small><small>指定话题：@群组用户名|123。</small></label><label>默认话题线程 ID（可选）<input v-model="settings.telegram_thread_id" :disabled="disabled" placeholder="普通私聊、频道留空"><small>用于未单独指定话题的目标。</small></label></div>
      <p>逐个发送，间隔至少3秒；聚合时同剧同季链接换行合并，全部目标成功后才删源。</p>
      <p>使用个人账号发送，仅发送链接。修改目标后请保存设置。</p>
    </article>

    <article class="card">
      <h3>FUCK孤本</h3>
      <div class="switches"><label class="switch"><input v-model="settings.ordinary_upload_telegram_enabled" type="checkbox" :disabled="disabled">普通上传完成后独立转发</label><label class="switch"><input v-model="settings.instant_upload_telegram_enabled" type="checkbox" :disabled="disabled">秒传完成后独立转发</label></div>
      <p>仅对已确认秒传或普通上传且通过大小与SHA1核验的文件，按各自开关发送；与上方常规转发目标及开关独立。复用已授权的 Telegram 个人账号。</p>
      <div class="fields telegram-targets"><label>孤本专用接收目标（多个）<textarea v-model="settings.ordinary_upload_telegram_targets" :disabled="disabled" rows="1" placeholder="@孤本接收机器人, @频道用户名, -1001234567890" /><small>支持用户名、Chat ID或 t.me 链接，最多50个；逗号、分号或换行分隔。</small><small>指定话题：@群组用户名|123。</small></label><label>默认话题线程 ID（可选）<input v-model="settings.ordinary_upload_telegram_thread_id" :disabled="disabled" placeholder="普通私聊、频道留空"><small>用于未单独指定话题的目标。</small></label></div>
      <div class="fields telegram-wait-fields"><label>孤本延迟转发秒数<input v-model.number="settings.orphan_telegram_forward_delay" type="number" min="0" max="86400" :disabled="disabled"><small>仅延迟本卡片的孤本独立转存，不影响常规 ED2K 转发；0 表示立即投递。</small></label></div>
    </article>

    <article class="card" data-testid="telegram-account">
      <div class="card-header"><h3>Telegram 账号</h3><button type="button" :disabled="disabled || auth.pending" @click="accountAction('save', { api_id: account.api_id, api_hash: account.api_hash })">保存账号设置</button></div>
      <p>使用个人账号发送；API ID和API Hash可从 my.telegram.org 获取，无需终端命令。</p>
      <div class="fields"><label>API ID<input v-model.trim="account.api_id" inputmode="numeric" :disabled="disabled || auth.pending" autocomplete="off"></label><label>API Hash<input v-model.trim="account.api_hash" type="password" :disabled="disabled || auth.pending" autocomplete="new-password" :placeholder="auth.api_hash_configured ? '已配置；留空保持不变' : '32 位字符串'"></label></div>
      <p class="account-status" role="status">{{ auth.logged_in ? 'Telegram 已登录 · 可以发送链接' : auth.pending ? (auth.password_required ? '等待两步验证密码' : '等待登录验证码') : 'Telegram 尚未登录' }}<span v-if="auth.pending"> · 剩余 {{ auth.expires_in }} 秒</span></p>
      <div v-if="!auth.logged_in" class="fields"><label v-if="!auth.password_required">手机号（国际格式）<input v-model.trim="account.phone" type="tel" :disabled="disabled || auth.pending" placeholder="+8613800000000" autocomplete="off"></label><label v-if="auth.pending && !auth.password_required">验证码<input v-model="account.code" inputmode="numeric" type="password" autocomplete="off" :disabled="disabled" placeholder="查看 Telegram 官方服务消息"></label><label v-if="auth.password_required">两步验证密码<input v-model="account.password" type="password" autocomplete="off" :disabled="disabled" placeholder="仅本次登录使用，不保存"></label></div>
      <div class="actions"><button v-if="!auth.logged_in && !auth.pending" type="button" :disabled="disabled || !auth.api_hash_configured || auth.retry_in > 0 || !account.phone" @click="accountAction('send_code', { phone: account.phone })">{{ auth.retry_in > 0 ? `请等待 ${auth.retry_in} 秒` : '发送验证码' }}</button><button v-if="auth.pending" type="button" :disabled="disabled || (auth.password_required ? !account.password : !account.code)" @click="accountAction('sign_in', { code: account.code, password: account.password })">{{ auth.password_required ? '验证密码并登录' : '验证并登录' }}</button><button v-if="auth.pending" type="button" class="secondary" :disabled="disabled" @click="accountAction('cancel')">取消本次登录</button><button v-if="auth.logged_in || auth.session_present" type="button" class="danger" :disabled="disabled" @click="logout">退出登录</button><button type="button" class="secondary" :disabled="disabled" @click="work(refreshAuth)">刷新登录状态</button></div>
      <small>API Hash不回显；验证码和密码仅用于本次登录，Session只保存在本地。</small>
    </article>
  </section>
</template>

<style scoped>
.confirm-backdrop{position:fixed;inset:0;z-index:10000;display:grid;place-items:center;padding:20px;background:rgba(0,0,0,.62)}.confirm-dialog{width:min(560px,100%);padding:24px;border:1px solid rgba(var(--v-theme-on-surface),.2);border-radius:14px;background:rgb(var(--v-theme-surface));box-shadow:0 16px 48px rgba(0,0,0,.35)}.confirm-dialog h3{margin-bottom:12px}.confirm-dialog .actions{justify-content:flex-end}
.cloud-browser{border:1px solid rgba(var(--v-theme-on-surface),.16);border-radius:10px;padding:12px}.cloud-folders{display:flex;flex-wrap:wrap;gap:10px;max-height:220px;overflow:auto}.cloud-folders button{overflow-wrap:anywhere;max-width:100%}
.fields.telegram-targets textarea{line-height:20px;overflow:hidden;scrollbar-width:none}.telegram-targets textarea::-webkit-scrollbar{display:none}.telegram-switches{align-items:center;flex-wrap:nowrap}
.fields textarea{width:100%;border:1px solid rgba(var(--v-theme-on-surface),.25);border-radius:9px;padding:13px 15px;background:rgba(var(--v-theme-on-surface),.025);color:inherit;font:inherit;resize:vertical}.telegram-targets textarea,.telegram-targets input{height:48px;min-height:48px;box-sizing:border-box}.fields textarea:focus{outline:2px solid rgb(var(--v-theme-primary));outline-offset:2px}.monitor-roots{height:48px;min-height:48px;box-sizing:border-box}.fields .full-width{grid-column:1 / -1}
.header-actions{display:flex;align-items:center;justify-content:flex-end;gap:12px;flex-wrap:wrap;margin-left:auto}.header-actions button{white-space:nowrap}
.ed2k-panel{padding:24px;max-width:1220px;margin:auto;color:rgb(var(--v-theme-on-surface));overflow:auto;max-height:85dvh;font-size:15px}.ed2k-header,.card-header{display:flex;align-items:center;justify-content:space-between;gap:20px;flex-wrap:wrap}.ed2k-header{margin-bottom:24px}h2,h3{margin:0;font-weight:650}h2{font-size:24px}h3{font-size:20px}p{margin:16px 0;color:rgba(var(--v-theme-on-surface),.72);line-height:1.7}.card{padding:26px;margin-bottom:22px;border:1px solid rgba(var(--v-theme-on-surface),.16);border-radius:15px;background:rgba(var(--v-theme-on-surface),.025)}.fields{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:24px;margin:22px 0}.fields label{display:flex;flex-direction:column;gap:10px;min-width:0}.fields input,.fields select{width:100%;border:1px solid rgba(var(--v-theme-on-surface),.25);border-radius:9px;padding:13px 15px;min-height:48px;background:rgba(var(--v-theme-on-surface),.025);color:inherit;font:inherit}.fields select option{background:rgb(var(--v-theme-surface));color:rgb(var(--v-theme-on-surface))}.fields input:focus,.fields select:focus{outline:2px solid rgb(var(--v-theme-primary));outline-offset:2px}small{color:rgba(var(--v-theme-on-surface),.62);line-height:1.7}.switches{display:flex;flex-wrap:wrap;gap:20px;margin:22px 0}.switch{display:flex;align-items:center;gap:10px;cursor:pointer}.switch input{width:18px;height:18px;accent-color:rgb(var(--v-theme-primary))}.actions{display:flex;gap:12px;flex-wrap:wrap;margin:22px 0}button{padding:12px 20px;border:0;border-radius:9px;color:rgb(var(--v-theme-on-primary));background:rgb(var(--v-theme-primary));font:inherit;cursor:pointer;min-height:44px}.secondary{background:rgba(var(--v-theme-primary),.13);color:rgb(var(--v-theme-primary))}.danger{color:#ef8585;background:rgba(220,60,60,.15)}button:disabled{opacity:.45;cursor:not-allowed}.message{padding:16px 20px;border-radius:10px;margin:16px 0;overflow-wrap:anywhere}.error{background:rgba(230,65,65,.14);color:#ed9696}.success{background:rgba(60,180,110,.14);color:#79c99e}.warning{color:#e7b36a}.account-status{font-weight:600}@media(max-width:650px){.ed2k-panel{padding:14px}.card{padding:18px}.fields{grid-template-columns:1fr;gap:20px}.card-header{align-items:flex-start}.telegram-switches{gap:8px}.telegram-switches .switch{white-space:nowrap;font-size:12px}button{padding:11px 15px}}
</style>

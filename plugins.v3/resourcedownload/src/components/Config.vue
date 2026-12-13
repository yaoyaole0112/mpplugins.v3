<script setup>
import { onMounted } from 'vue'
import ResourceDownloadWorkbench from './ResourceDownloadWorkbench.vue'

defineProps({
  initialConfig: { type: Object, default: () => ({}) },
  api: { type: Object, default: () => ({}) },
})

const emit = defineEmits(['layout', 'close'])

onMounted(() => {
  emit('layout', { maxWidth: '80rem' })
})
</script>

<template>
  <ResourceDownloadWorkbench
    :api="api"
    plugin-id="ResourceDownload"
    initial-tab="config"
    show-close
    compact
    @close="$emit('close')"
  />
</template>

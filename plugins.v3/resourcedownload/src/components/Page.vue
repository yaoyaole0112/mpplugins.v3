<script setup>
import ResourceDownloadWorkbench from './ResourceDownloadWorkbench.vue'

defineProps({
  api: { type: Object, default: () => ({}) },
})

defineEmits(['action', 'close'])
</script>

<template>
  <ResourceDownloadWorkbench
    :api="api"
    plugin-id="ResourceDownload"
    show-close
    compact
    @action="$emit('action')"
    @close="$emit('close')"
  />
</template>

<script setup>
import ResourceDownloadWorkbench from './ResourceDownloadWorkbench.vue'

defineProps({
  api: { type: Object, default: () => ({}) },
  navKey: { type: String, default: 'main' },
  pluginId: { type: String, default: 'ResourceDownload' },
})

defineEmits(['action'])
</script>

<template>
  <ResourceDownloadWorkbench :api="api" :plugin-id="pluginId" @action="$emit('action')" />
</template>

<script setup>
defineProps({
  modelValue: { type: Number, required: true },
  total: { type: Number, required: true },
})
const emit = defineEmits(['update:modelValue'])
</script>

<template>
  <div class="local-approval__pagination">
    <div v-if="total > 20" class="local-approval__pagination-control">
      <VPagination :model-value="modelValue" :length="Math.ceil(total / 20)" :total-visible="3"
        @update:model-value="emit('update:modelValue', $event)" />
    </div>
    <span class="local-approval__total text-caption text-medium-emphasis">共 {{ total }} 条</span>
  </div>
</template>

<style scoped>
.local-approval__pagination { display: grid; grid-template-columns: minmax(0, 1fr) auto minmax(0, 1fr); align-items: center; min-block-size: 52px; margin-block-start: 8px; }
.local-approval__pagination-control { grid-column: 2; min-inline-size: 0; }
.local-approval__total { grid-column: 3; justify-self: end; white-space: nowrap; }
@media (max-width: 599px) {
  .local-approval__pagination { grid-template-columns: minmax(0, 1fr) auto; column-gap: 8px; }
  .local-approval__pagination-control { grid-column: 1; }
  .local-approval__total { grid-column: 2; }
}
</style>

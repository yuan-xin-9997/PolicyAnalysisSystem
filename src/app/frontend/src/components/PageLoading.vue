<script setup lang="ts">
withDefaults(defineProps<{ label: string; rows?: number }>(), { rows: 4 })
</script>

<template>
  <div class="page-loading" role="status" :aria-label="label">
    <div class="page-loading-head">
      <span class="loading-spinner" aria-hidden="true"></span>
      <span>{{ label }}</span>
    </div>
    <div class="page-loading-rows" aria-hidden="true">
      <span v-for="index in rows" :key="index" class="page-loading-row"></span>
    </div>
  </div>
</template>

<script setup lang="ts">
defineProps<{
  label: string;
  value: string | number;
  hint?: string;
  tone?: 'default' | 'warn' | 'ok';
}>();
</script>

<template>
  <div class="stat-card" :class="`tone-${tone ?? 'default'}`">
    <div class="stat-label">{{ label }}</div>
    <div class="stat-value">{{ value }}</div>
    <div v-if="hint" class="stat-hint">{{ hint }}</div>
  </div>
</template>

<style scoped>
.stat-card {
  background: #fff;
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 1rem 1.1rem;
  min-width: 0;
}
.stat-label { color: #64748b; font-size: 0.85rem; }
.stat-value {
  font-size: 1.6rem;
  font-weight: 700;
  color: #0f172a;
  margin: 0.25rem 0;
  word-break: break-all;
}
.tone-warn .stat-value { color: #b45309; }
.tone-ok .stat-value { color: #15803d; }
.stat-hint { color: #94a3b8; font-size: 0.8rem; word-break: break-all; }
</style>

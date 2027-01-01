<script setup lang="ts">
import { computed } from 'vue';

const props = defineProps<{ value: number }>();
const pct = computed(() => Math.round(Math.min(Math.max(props.value, 0), 1) * 100));
const tone = computed(() =>
  props.value >= 0.75 ? 'ok' : props.value >= 0.5 ? 'warn' : 'bad',
);
</script>

<template>
  <span class="conf">
    <span class="conf-track">
      <span class="conf-fill" :class="tone" :style="{ width: `${pct}%` }"></span>
    </span>
    <span class="conf-text">{{ value.toFixed(2) }}</span>
  </span>
</template>

<style scoped>
.conf { display: inline-flex; align-items: center; gap: 0.45rem; }
.conf-track {
  display: inline-block;
  width: 72px;
  height: 8px;
  background: #e2e8f0;
  border-radius: 999px;
  overflow: hidden;
}
.conf-fill { display: block; height: 100%; border-radius: 999px; }
.conf-fill.ok { background: #16a34a; }
.conf-fill.warn { background: #d97706; }
.conf-fill.bad { background: #dc2626; }
.conf-text { font-variant-numeric: tabular-nums; color: #334155; }
</style>

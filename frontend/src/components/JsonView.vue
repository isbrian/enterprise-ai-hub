<script setup lang="ts">
import { computed, ref } from 'vue';

// 原始 JSON 檢視（可收合）：demo 時證明畫面數字來自真實 API 回應。
const props = defineProps<{ data: unknown; title?: string }>();
const open = ref(false);
const text = computed(() => JSON.stringify(props.data, null, 2));
</script>

<template>
  <div class="json-view">
    <button type="button" class="json-toggle" @click="open = !open">
      {{ open ? '▾' : '▸' }} {{ title ?? '原始 API 回應' }}
    </button>
    <pre v-if="open">{{ text }}</pre>
  </div>
</template>

<style scoped>
.json-view { margin-top: 0.75rem; }
.json-toggle {
  background: none;
  border: none;
  color: #2563eb;
  cursor: pointer;
  font-size: 0.85rem;
  padding: 0;
}
pre {
  background: #0f172a;
  color: #e2e8f0;
  padding: 0.85rem;
  border-radius: 8px;
  overflow: auto;
  font-size: 0.8rem;
  max-height: 320px;
}
</style>

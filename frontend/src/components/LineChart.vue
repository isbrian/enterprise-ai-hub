<script setup lang="ts">
import { computed } from 'vue';

// 手寫 SVG 折線圖（不引入圖表庫）：歷史尾段（灰）＋預測段（藍，促銷日紅點）。
const props = defineProps<{
  history: number[];
  forecast: { date: string; qty: number; is_promo: boolean }[];
}>();

const W = 720;
const H = 260;
const PAD = { top: 16, right: 16, bottom: 34, left: 44 };

const allValues = computed(() => [
  ...props.history,
  ...props.forecast.map((f) => f.qty),
]);
const maxY = computed(() => Math.max(...allValues.value, 1) * 1.15);
const totalPoints = computed(() => props.history.length + props.forecast.length);

function x(i: number): number {
  const span = Math.max(totalPoints.value - 1, 1);
  return PAD.left + (i / span) * (W - PAD.left - PAD.right);
}
function y(v: number): number {
  return H - PAD.bottom - (v / maxY.value) * (H - PAD.top - PAD.bottom);
}

const historyLine = computed(() =>
  props.history.map((v, i) => `${x(i)},${y(v)}`).join(' '),
);
// 預測線從最後一個歷史點接續，避免視覺斷裂
const forecastLine = computed(() => {
  const start =
    props.history.length > 0
      ? `${x(props.history.length - 1)},${y(props.history[props.history.length - 1])} `
      : '';
  return (
    start +
    props.forecast
      .map((f, i) => `${x(props.history.length + i)},${y(f.qty)}`)
      .join(' ')
  );
});
const yTicks = computed(() =>
  [0, 0.25, 0.5, 0.75, 1].map((r) => ({
    value: Math.round(maxY.value * r),
    y: y(maxY.value * r),
  })),
);
const firstForecastDate = computed(() => props.forecast[0]?.date ?? '');
const lastForecastDate = computed(
  () => props.forecast[props.forecast.length - 1]?.date ?? '',
);
</script>

<template>
  <svg
    :viewBox="`0 0 ${W} ${H}`"
    class="line-chart"
    role="img"
    aria-label="需求預測折線圖"
  >
    <g v-for="tick in yTicks" :key="tick.value">
      <line
        :x1="PAD.left" :x2="W - PAD.right" :y1="tick.y" :y2="tick.y"
        stroke="#e2e8f0" stroke-width="1"
      />
      <text :x="PAD.left - 8" :y="tick.y + 4" text-anchor="end" class="axis">
        {{ tick.value }}
      </text>
    </g>
    <polyline
      v-if="history.length" :points="historyLine" fill="none"
      stroke="#94a3b8" stroke-width="2"
    />
    <polyline
      v-if="forecast.length" :points="forecastLine" fill="none"
      stroke="#2563eb" stroke-width="2.5"
    />
    <g v-for="(f, i) in forecast" :key="f.date">
      <circle
        :cx="x(history.length + i)" :cy="y(f.qty)" r="3.5"
        :fill="f.is_promo ? '#dc2626' : '#2563eb'"
      >
        <title>{{ f.date }}：{{ f.qty }}{{ f.is_promo ? '（促銷日）' : '' }}</title>
      </circle>
    </g>
    <text :x="PAD.left" :y="H - 10" class="axis">歷史近 {{ history.length }} 天</text>
    <text :x="W - PAD.right" :y="H - 10" text-anchor="end" class="axis">
      預測 {{ firstForecastDate }} ～ {{ lastForecastDate }}（紅點＝促銷日）
    </text>
  </svg>
</template>

<style scoped>
.line-chart { width: 100%; height: auto; display: block; }
.axis { font-size: 11px; fill: #64748b; }
</style>

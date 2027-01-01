<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { api } from '../api';
import type { DemandForecast, StockoutRiskResponse } from '../types';
import LineChart from '../components/LineChart.vue';
import JsonView from '../components/JsonView.vue';

const branch = ref('branch-a');
const sku = ref('SKU-001');
const horizon = ref(14);
const forecast = ref<DemandForecast | null>(null);
const risk = ref<StockoutRiskResponse | null>(null);
const loading = ref(false);
const error = ref('');

const riskLabel: Record<string, string> = {
  high: '高風險',
  medium: '中風險',
  low: '低風險',
};

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const [f, r] = await Promise.all([
      api.predictDemand(branch.value, sku.value, horizon.value),
      api.stockoutRisk(branch.value, sku.value),
    ]);
    forecast.value = f;
    risk.value = r;
  } catch (e) {
    error.value = e instanceof Error ? e.message : '查詢失敗';
  } finally {
    loading.value = false;
  }
}

onMounted(load);
</script>

<template>
  <section>
    <div class="page-head"><h2>需求預測 / 缺貨風險</h2></div>

    <form class="panel form-row" @submit.prevent="load">
      <label>據點
        <select v-model="branch">
          <option value="branch-a">branch-a</option>
          <option value="branch-b">branch-b</option>
          <option value="branch-c">branch-c</option>
        </select>
      </label>
      <label>SKU <input v-model.trim="sku" size="12" /></label>
      <label>預測天數
        <input v-model.number="horizon" type="number" min="1" max="60" />
      </label>
      <button type="submit" class="btn primary" :disabled="loading">
        {{ loading ? '計算中…' : '查詢' }}
      </button>
      <span v-if="forecast" class="muted small">
        engine：{{ forecast.engine }}（降級路徑會在此標示，不假裝 ML）
      </span>
    </form>

    <p v-if="error" class="banner error">{{ error }}</p>
    <p v-else-if="loading && !forecast" class="muted">載入中…</p>

    <div v-if="forecast" class="panel">
      <h3>{{ forecast.branch }} / {{ forecast.sku }} 未來 {{ forecast.horizon }} 天需求</h3>
      <LineChart :history="forecast.history_tail" :forecast="forecast.forecast" />
      <JsonView :data="forecast" />
    </div>

    <div v-if="risk" class="panel">
      <h3>缺貨風險（未來 7 天）</h3>
      <div class="risk-grid">
        <div>
          <div class="risk-prob" :class="`risk-${risk.stockout_risk.risk_level}`">
            {{ Math.round(risk.stockout_risk.stockout_probability * 100) }}%
          </div>
          <div class="muted">
            {{ riskLabel[risk.stockout_risk.risk_level] ?? risk.stockout_risk.risk_level }}
            ・現有庫存 {{ risk.on_hand }} 件（快照 {{ risk.snapshot_date }}）
          </div>
        </div>
        <ul class="drivers">
          <li>庫存覆蓋 {{ risk.stockout_risk.cover_days }} 天，7 天預測需求
            {{ risk.stockout_risk.demand_7d }} 件</li>
          <li v-for="d in risk.stockout_risk.drivers" :key="d">{{ d }}</li>
        </ul>
      </div>
      <p class="muted small">方法：{{ risk.stockout_risk.method }}</p>
      <JsonView :data="risk" />
    </div>
  </section>
</template>

<style scoped>
.risk-grid {
  display: grid;
  grid-template-columns: 220px 1fr;
  gap: 1.5rem;
  align-items: start;
}
.risk-prob { font-size: 2.6rem; font-weight: 800; line-height: 1.1; }
.risk-high { color: #dc2626; }
.risk-medium { color: #d97706; }
.risk-low { color: #16a34a; }
.drivers { margin: 0; padding-left: 1.2rem; color: #334155; }
.drivers li { margin: 0.3rem 0; }
@media (max-width: 720px) {
  .risk-grid { grid-template-columns: 1fr; }
}
</style>

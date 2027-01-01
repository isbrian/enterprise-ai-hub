<script setup lang="ts">
import { onMounted, ref } from 'vue';
import { api } from '../api';
import type { Health } from '../types';
import StatCard from '../components/StatCard.vue';

// 評測結果為靜態表：數字來自 2026-12-30 本機實跑 eval 與回測報告，
// 不是即時計算；來源與邊界在表下註明，不假裝即時數據。
const evalRows = [
  { name: 'RAG 嚴格問答', score: '16 / 16', note: '含查無拒答、規則攔截' },
  { name: 'NL2SQL 唯讀把關', score: '29 / 29', note: '危險 SQL 攔截 100%' },
  { name: 'Agent 工具呼叫', score: '13 / 13', note: '未核准寫入 0 次' },
  { name: '文件抽取欄位', score: '72 / 72', note: '12 份文件 exact match' },
  {
    name: '需求預測回測 WAPE（ridge 服務引擎）',
    score: '單步 0.2627／7天 0.2628',
    note: '合成資料、時間切分、一般設定（72 序列×90 天，2026-12-30）：四線比較 naive 0.3556／0.3571、移動平均 0.2746／0.2740、ridge 0.2627／0.2628（vs naive +26.12%／+26.41%、vs 移動平均 +4.33%／+4.09%）、HGB 候選 0.2988／0.2938',
  },
];

const health = ref<Health | null>(null);
const pendingTickets = ref<number | null>(null);
const etlJobs = ref<number | null>(null);
const extractQueue = ref<number | null>(null);
const loading = ref(true);
const error = ref('');

async function load() {
  loading.value = true;
  error.value = '';
  // 各數字獨立載入：單一 API 失敗只讓該卡顯示 —，不整頁白屏。
  const [h, t, j, q] = await Promise.allSettled([
    api.health(),
    api.tickets('pending_approval'),
    api.etlJobs(),
    api.extractQueue(),
  ]);
  if (h.status === 'fulfilled') health.value = h.value;
  else error.value = h.reason instanceof Error ? h.reason.message : '載入失敗';
  pendingTickets.value =
    t.status === 'fulfilled' ? t.value.tickets.length : null;
  etlJobs.value = j.status === 'fulfilled' ? j.value.jobs.length : null;
  extractQueue.value =
    q.status === 'fulfilled' ? q.value.queue.length : null;
  loading.value = false;
}

onMounted(load);
</script>

<template>
  <section>
    <div class="page-head">
      <h2>儀表板</h2>
      <button type="button" class="btn ghost" :disabled="loading" @click="load">
        {{ loading ? '載入中…' : '重新整理' }}
      </button>
    </div>

    <p v-if="error" class="banner error">{{ error }}</p>

    <div class="grid cards">
      <StatCard
        label="服務狀態"
        :value="health ? health.status : '—'"
        :hint="health ? `${health.app} v${health.version}` : '尚未連線'"
        :tone="health?.status === 'ok' ? 'ok' : 'warn'"
      />
      <StatCard
        label="LLM Provider"
        :value="health?.llm_provider ?? '—'"
        :hint="
          health
            ? health.llm_degraded
              ? `降級中：${health.llm_degrade_reason}`
              : 'mock 為本機備援，正式目標 Azure OpenAI'
            : ''
        "
        :tone="health?.llm_degraded ? 'warn' : 'default'"
      />
      <StatCard
        label="預測模型版本"
        :value="health?.model_version ?? '—'"
        :hint="health?.feature_marker ?? ''"
      />
      <StatCard
        label="待核准工單"
        :value="pendingTickets ?? '—'"
        hint="Agent 寫入需主管核准才生效"
        :tone="pendingTickets ? 'warn' : 'default'"
      />
      <StatCard label="ETL 匯入工作" :value="etlJobs ?? '—'" hint="含隔離/去重報告" />
      <StatCard
        label="抽取人工確認佇列"
        :value="extractQueue ?? '—'"
        hint="低信心/驗證失敗文件"
        :tone="extractQueue ? 'warn' : 'default'"
      />
    </div>

    <div class="panel">
      <h3>AI 評測結果（靜態表）</h3>
      <table class="table">
        <thead>
          <tr><th>項目</th><th>分數</th><th>備註</th></tr>
        </thead>
        <tbody>
          <tr v-for="row in evalRows" :key="row.name">
            <td>{{ row.name }}</td>
            <td class="num">{{ row.score }}</td>
            <td class="muted">{{ row.note }}</td>
          </tr>
        </tbody>
      </table>
      <p class="muted small">
        來源：2026-12-30 實跑 <code>scripts/run_eval.py</code> 與
        <code>scripts/backtest.py</code>；合成資料、時間切分、一般設定，門檻見 eval/README.md 與 ADR-002。
        此表為靜態呈現，非即時計算。
      </p>
    </div>
  </section>
</template>

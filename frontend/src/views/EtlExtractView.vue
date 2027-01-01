<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { api, fileToBase64, textToBase64 } from '../api';
import type {
  ExtractQueueItem,
  ExtractResponse,
  ImportReport,
} from '../types';
import ConfidenceBar from '../components/ConfidenceBar.vue';
import JsonView from '../components/JsonView.vue';

// 內嵌範例（與骨架頁相同）：orders.csv 含故意錯誤列與重複主鍵。
const SAMPLE_ORDERS_CSV = [
  'order_id,date,branch,sku,qty,unit_price,amount',
  'ORD-1001,2026-12-01,branch-a,SKU-001,10,12000,120000',
  'ORD-1002,2026-13-40,branch-a,SKU-001,2,12000,24000',
  'ORD-1001,2026-12-01,branch-a,SKU-001,10,12000,120000',
].join('\n');

const SAMPLE_INVOICE = [
  '統一發票', '發票號碼：AB-12345678', '開立日期：2026-12-21',
  '據點：branch-b', '品號：SKU-003', '數量：2', '單價：NT$ 42,500',
  '小計：NT$ 85,000', '稅額：NT$ 4,250', '總計：NT$ 89,250',
].join('\n');

const SAMPLE_REPAIR_PASS = [
  '維修報告',
  '維修單號：RPT-20261201',
  '維修日期：2026-12-20',
  '據點：A 據點',
  '品號：SKU-001',
  '故障描述：馬達異音，運轉時震動明顯',
  '處理方式：更換馬達軸承並重新校正',
  '處理結果：修復完成，試運轉正常',
  '工時：2.5 小時',
  '零件費：NT$ 3,200',
  '總金額：NT$ 5,200',
].join('\n');

const SAMPLE_REPAIR_LOW_CONF = [
  '維修報告', '工單號碼：WO-2026-001', '日期：2026-12-20',
  '據點：branch-a', '品號：SKU-001', '工時：2.5', '費用：NT$ 3,600',
  '處理結果：更換主機板後測試正常',
].join('\n');

const report = ref<ImportReport | null>(null);
const jobs = ref<ImportReport[]>([]);
const extractResult = ref<ExtractResponse | null>(null);
const queue = ref<ExtractQueueItem[]>([]);
const uploadKind = ref('orders');
const docType = ref('invoice');
const loading = ref('');
const error = ref('');

const fieldRows = computed(() => {
  if (!extractResult.value) return [];
  const { fields, confidence, field_errors } = extractResult.value;
  const keys = new Set([...Object.keys(fields), ...Object.keys(confidence)]);
  return [...keys].map((key) => ({
    key,
    value: fields[key] ?? '—',
    confidence: confidence[key] ?? 0,
    error: field_errors[key] ?? '',
  }));
});

async function run(key: string, fn: () => Promise<void>) {
  loading.value = key;
  error.value = '';
  try {
    await fn();
  } catch (e) {
    error.value = e instanceof Error ? e.message : '操作失敗';
  } finally {
    loading.value = '';
  }
}

const importSample = () =>
  run('sample', async () => {
    report.value = await api.etlImport(
      'orders.csv', 'orders', textToBase64(SAMPLE_ORDERS_CSV),
    );
    await loadJobs();
  });

async function onFileChange(event: Event) {
  const input = event.target as HTMLInputElement;
  const file = input.files?.[0];
  if (!file) return;
  await run('upload', async () => {
    const base64 = await fileToBase64(file);
    report.value = await api.etlImport(file.name, uploadKind.value, base64);
    await loadJobs();
  });
  input.value = '';
}

async function loadJobs() {
  const res = await api.etlJobs();
  jobs.value = [...res.jobs].reverse();
}

const extractSample = (variant: 'default' | 'pass' | 'low_conf' = 'default') =>
  run(`extract:${variant}`, async () => {
    const text =
      docType.value === 'invoice'
        ? SAMPLE_INVOICE
        : variant === 'low_conf'
          ? SAMPLE_REPAIR_LOW_CONF
          : SAMPLE_REPAIR_PASS;
    extractResult.value = await api.extractDocument(docType.value, text);
    await loadQueue();
  });

async function loadQueue() {
  const res = await api.extractQueue();
  queue.value = res.queue;
}

onMounted(() => {
  // 初始載入失敗不擋頁面（錯誤顯示在 banner，功能仍可重試）
  void Promise.allSettled([loadJobs(), loadQueue()]);
});
</script>

<template>
  <section>
    <div class="page-head"><h2>ETL 匯入 / 文件抽取</h2></div>
    <p v-if="error" class="banner error">{{ error }}</p>

    <div class="panel">
      <h3>ETL 匯入</h3>
      <p class="muted small">
        支援 CSV／XLSX／TXT／MD／PDF；錯誤列隔離不中斷整批，主鍵去重，
        掃描 PDF 回報需 OCR。範例 orders.csv 含故意錯誤列與重複主鍵。
      </p>
      <div class="form-row">
        <button
          type="button" class="btn primary" :disabled="!!loading"
          @click="importSample"
        >
          {{ loading === 'sample' ? '匯入中…' : '匯入範例 orders.csv' }}
        </button>
        <label>上傳種類
          <select v-model="uploadKind">
            <option value="orders">orders（訂單）</option>
            <option value="inventory">inventory（庫存）</option>
            <option value="tickets">tickets（工單）</option>
            <option value="knowledge">knowledge（知識文件）</option>
          </select>
        </label>
        <label class="file-label">
          選擇檔案上傳
          <input type="file" accept=".csv,.xlsx,.txt,.md,.pdf" @change="onFileChange" />
        </label>
      </div>

      <div v-if="report" class="report">
        <p>
          <strong>{{ report.filename }}</strong>
          <span class="badge">{{ report.status }}</span>
          <span class="badge muted-badge">engine：{{ report.engine || '—' }}</span>
          <span class="muted small">{{ report.job_id }}・{{ report.duration_ms }} ms</span>
        </p>
        <div class="report-nums">
          <span>總列數 <strong>{{ report.total_rows }}</strong></span>
          <span class="ok-text">成功 <strong>{{ report.succeeded }}</strong></span>
          <span class="warn-text">隔離 <strong>{{ report.quarantined_count }}</strong></span>
          <span>去重 <strong>{{ report.duplicates }}</strong></span>
        </div>
        <table v-if="report.quarantined.length" class="table">
          <thead><tr><th>列號</th><th>隔離原因</th></tr></thead>
          <tbody>
            <tr v-for="q in report.quarantined" :key="q.row">
              <td>第 {{ q.row }} 列</td>
              <td>{{ q.reasons.join('；') }}</td>
            </tr>
          </tbody>
        </table>
        <JsonView :data="report" title="ImportReport 原始回應" />
      </div>

      <h4>匯入工作紀錄</h4>
      <p v-if="jobs.length === 0" class="muted">尚無匯入工作。</p>
      <table v-else class="table">
        <thead>
          <tr><th>工作</th><th>檔案</th><th>狀態</th><th>成功/隔離/去重</th></tr>
        </thead>
        <tbody>
          <tr v-for="j in jobs" :key="j.job_id">
            <td class="small">{{ j.job_id }}</td>
            <td>{{ j.filename }}（{{ j.kind }}）</td>
            <td>{{ j.status }}</td>
            <td class="num">{{ j.succeeded }} / {{ j.quarantined_count }} / {{ j.duplicates }}</td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="panel">
      <h3>文件抽取</h3>
      <p class="muted small">
        結構化欄位＋每欄信心；整體信心低於 0.75、必填缺失或驗證失敗進人工確認佇列。
      </p>
      <div class="form-row">
        <label>文件型別
          <select v-model="docType">
            <option value="invoice">發票</option>
            <option value="repair_report">維修報告</option>
          </select>
        </label>
        <button
          v-if="docType === 'invoice'"
          type="button" class="btn primary" :disabled="!!loading"
          @click="extractSample('default')"
        >
          {{ loading === 'extract:default' ? '抽取中…' : '抽取範例文件' }}
        </button>
        <template v-else>
          <button
            type="button" class="btn primary" :disabled="!!loading"
            @click="extractSample('pass')"
          >
            {{ loading === 'extract:pass' ? '抽取中…' : '抽取通過範例（預期：通過）' }}
          </button>
          <button
            type="button" class="btn ghost" :disabled="!!loading"
            @click="extractSample('low_conf')"
          >
            {{ loading === 'extract:low_conf' ? '抽取中…' : '抽取低信心範例（預期：進入人工佇列）' }}
          </button>
        </template>
      </div>

      <div v-if="extractResult">
        <p>
          <span class="badge" :class="extractResult.needs_review ? 'danger' : 'ok'">
            {{ extractResult.needs_review ? '需人工確認' : '通過，不需人工確認' }}
          </span>
          <span class="badge muted-badge">
            {{ extractResult.method }}・{{ extractResult.provider }}
          </span>
          <span class="muted small">
            整體信心 {{ extractResult.overall_confidence.toFixed(2) }}
          </span>
        </p>
        <table class="table">
          <thead><tr><th>欄位</th><th>值</th><th>信心</th><th>驗證</th></tr></thead>
          <tbody>
            <tr v-for="row in fieldRows" :key="row.key">
              <td><code>{{ row.key }}</code></td>
              <td>{{ row.value }}</td>
              <td><ConfidenceBar :value="row.confidence" /></td>
              <td class="error-text">{{ row.error }}</td>
            </tr>
          </tbody>
        </table>
        <JsonView :data="extractResult" title="抽取原始回應" />
      </div>

      <h4>人工確認佇列</h4>
      <p v-if="queue.length === 0" class="muted">佇列為空（低信心文件才會進來）。</p>
      <table v-else class="table">
        <thead><tr><th>佇列</th><th>型別</th><th>信心</th><th>原因</th></tr></thead>
        <tbody>
          <tr v-for="item in queue" :key="item.queue_id">
            <td class="small">{{ item.queue_id }}</td>
            <td>{{ item.doc_type }}</td>
            <td><ConfidenceBar :value="item.overall_confidence" /></td>
            <td>{{ item.reasons.join('；') }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.badge {
  font-size: 0.8rem;
  border-radius: 999px;
  padding: 0.15rem 0.6rem;
  background: #e0e7ff;
  color: #3730a3;
  margin-left: 0.4rem;
}
.badge.ok { background: #dcfce7; color: #166534; }
.badge.danger { background: #fee2e2; color: #991b1b; }
.badge.muted-badge { background: #e2e8f0; color: #475569; }
.report-nums {
  display: flex;
  gap: 1.5rem;
  flex-wrap: wrap;
  margin: 0.75rem 0;
  font-size: 1.02rem;
}
.ok-text { color: #15803d; }
.warn-text { color: #b45309; }
.error-text { color: #991b1b; }
.file-label {
  display: inline-flex;
  align-items: center;
  gap: 0.5rem;
  border: 1px dashed #94a3b8;
  border-radius: 8px;
  padding: 0.45rem 0.8rem;
  cursor: pointer;
  background: #f8fafc;
}
</style>

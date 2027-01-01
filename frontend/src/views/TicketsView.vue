<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { api } from '../api';
import type { AuditEntry, Ticket } from '../types';

const tickets = ref<Ticket[]>([]);
const auditLog = ref<AuditEntry[]>([]);
const filter = ref<'pending_approval' | 'decided' | 'all'>('pending_approval');
const loading = ref(false);
const actingId = ref('');
const error = ref('');
const notice = ref<{ text: string; kind: 'ok' | 'warn' } | null>(null);

const statusLabel: Record<string, string> = {
  pending_approval: '待核准',
  approved: '已核准',
  rejected: '已駁回',
};

const visibleTickets = computed(() => {
  if (filter.value === 'pending_approval') {
    return tickets.value.filter((t) => t.status === 'pending_approval');
  }
  if (filter.value === 'decided') {
    return tickets.value.filter((t) => t.status !== 'pending_approval');
  }
  return tickets.value;
});

function payloadText(t: Ticket): string {
  const p = t.payload;
  const parts = [p.branch, p.sku, p.qty ? `× ${p.qty}` : '']
    .filter(Boolean)
    .join(' ');
  return parts || JSON.stringify(p);
}

function fmtTime(iso: string | null): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleString('zh-TW');
}

async function load() {
  loading.value = true;
  error.value = '';
  try {
    const res = await api.tickets();
    tickets.value = res.tickets;
    auditLog.value = [...res.audit_log].reverse();
  } catch (e) {
    error.value = e instanceof Error ? e.message : '載入失敗';
  } finally {
    loading.value = false;
  }
}

async function decide(ticket: Ticket, action: 'approve' | 'reject') {
  actingId.value = ticket.id;
  error.value = '';
  notice.value = null;
  try {
    if (action === 'approve') {
      const res = await api.approveTicket(ticket.id);
      notice.value = res.applied
        ? { text: `工單 ${res.ticket.id} 已核准並生效：${res.apply_detail}`, kind: 'ok' }
        : { text: `工單 ${res.ticket.id} 已核准但未套用：${res.apply_detail}`, kind: 'warn' };
    } else {
      const res = await api.rejectTicket(ticket.id);
      notice.value = {
        text: `工單 ${res.ticket.id} 已駁回，未異動任何狀態。`,
        kind: 'ok',
      };
    }
    await load();
  } catch (e) {
    error.value = e instanceof Error ? e.message : '操作失敗';
  } finally {
    actingId.value = '';
  }
}

onMounted(load);
</script>

<template>
  <section>
    <div class="page-head">
      <h2>待核准工單</h2>
      <button type="button" class="btn ghost" :disabled="loading" @click="load">
        {{ loading ? '載入中…' : '重新整理' }}
      </button>
    </div>
    <p class="muted">
      Agent 只能建待核准工單；主管核准前不異動庫存或下採購單，每一步寫稽核日誌。
    </p>

    <p class="banner warn">
      Demo 未含身分驗證：任何能連到 API 的人都能核准；正式版需接 SSO 與角色權限（見 README 驗證邊界）
    </p>

    <div class="segmented" role="tablist" aria-label="工單篩選">
      <button
        type="button" :class="{ active: filter === 'pending_approval' }"
        @click="filter = 'pending_approval'"
      >
        待核准
      </button>
      <button
        type="button" :class="{ active: filter === 'decided' }"
        @click="filter = 'decided'"
      >
        已決
      </button>
      <button
        type="button" :class="{ active: filter === 'all' }"
        @click="filter = 'all'"
      >
        全部
      </button>
    </div>

    <p v-if="error" class="banner error">{{ error }}</p>
    <p v-if="notice" class="banner" :class="notice.kind">{{ notice.text }}</p>

    <div class="panel">
      <p v-if="loading && tickets.length === 0" class="muted">載入中…</p>
      <p v-else-if="visibleTickets.length === 0" class="muted">
        目前沒有{{ filter === 'pending_approval' ? '待核准' : '' }}工單。
        到「AI 助理」用 Agent 模式送「幫 SKU-001 建補貨單 50 台」即可建立。
      </p>
      <table v-else class="table">
        <thead>
          <tr>
            <th>工單</th><th>內容</th><th>狀態</th>
            <th>建立</th><th>決策</th><th></th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="t in visibleTickets" :key="t.id">
            <td>
              <strong>{{ t.id }}</strong>
              <div class="muted small">{{ t.kind }}・{{ t.requested_by }}</div>
            </td>
            <td>{{ payloadText(t) }}</td>
            <td>
              <span class="badge" :class="`st-${t.status}`">
                {{ statusLabel[t.status] ?? t.status }}
              </span>
            </td>
            <td class="small">{{ fmtTime(t.created_at) }}</td>
            <td class="small">
              <template v-if="t.decided_by">
                {{ t.decided_by }}<br />{{ fmtTime(t.decided_at) }}
              </template>
              <template v-else>—</template>
            </td>
            <td class="actions">
              <template v-if="t.status === 'pending_approval'">
                <button
                  type="button" class="btn primary small"
                  :disabled="actingId === t.id"
                  @click="decide(t, 'approve')"
                >
                  核准
                </button>
                <button
                  type="button" class="btn danger small"
                  :disabled="actingId === t.id"
                  @click="decide(t, 'reject')"
                >
                  駁回
                </button>
              </template>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <div class="panel">
      <h3>稽核日誌（最近 20 筆）</h3>
      <p v-if="auditLog.length === 0" class="muted">尚無紀錄。</p>
      <table v-else class="table">
        <thead>
          <tr><th>時間</th><th>動作</th><th>工單</th><th>操作者</th><th>明細</th></tr>
        </thead>
        <tbody>
          <tr v-for="(a, i) in auditLog" :key="i">
            <td class="small">{{ fmtTime(a.at) }}</td>
            <td>{{ a.action }}</td>
            <td>{{ a.ticket_id }}</td>
            <td>{{ a.actor }}</td>
            <td class="muted">{{ a.detail || '—' }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </section>
</template>

<style scoped>
.segmented {
  display: inline-flex;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  overflow: hidden;
  margin-bottom: 1rem;
  background: #fff;
}
.segmented button {
  border: none;
  background: #f8fafc;
  padding: 0.5rem 1rem;
  cursor: pointer;
  font-size: 0.95rem;
}
.segmented button.active { background: #2563eb; color: #fff; }
.badge {
  font-size: 0.8rem;
  border-radius: 999px;
  padding: 0.15rem 0.6rem;
  background: #e2e8f0;
  color: #334155;
}
.badge.st-pending_approval { background: #fef3c7; color: #92400e; }
.badge.st-approved { background: #dcfce7; color: #166534; }
.badge.st-rejected { background: #fee2e2; color: #991b1b; }
.banner.warn { background: #fef3c7; color: #92400e; }
.actions { white-space: nowrap; }
.actions .btn + .btn { margin-left: 0.4rem; }
</style>

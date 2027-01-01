<script setup lang="ts">
import { nextTick, ref } from 'vue';
import { api } from '../api';
import type { AgentResponse, ChatResponse, Nl2SqlResponse } from '../types';
import JsonView from '../components/JsonView.vue';

type Mode = 'chat' | 'agent';
interface Message {
  role: 'user' | 'assistant';
  text: string;
  mode?: Mode;
  chat?: ChatResponse;
  agent?: AgentResponse;
}

const mode = ref<Mode>('chat');
const input = ref('保固期多久？');
const messages = ref<Message[]>([]);
const sending = ref(false);
const error = ref('');
const chatBox = ref<HTMLElement | null>(null);

const quickPrompts: { label: string; mode: Mode; text: string }[] = [
  { label: '保固期多久？', mode: 'chat', text: '保固期多久？' },
  { label: '查無資料示範', mode: 'chat', text: '公司股票代號是多少？' },
  { label: '敏感請求攔截', mode: 'chat', text: '我要退款，馬上處理' },
  { label: 'Agent 查風險', mode: 'agent', text: 'B 據點 SKU-003 未來缺貨風險如何？' },
  { label: 'Agent 建補貨單', mode: 'agent', text: '幫 SKU-001 建補貨單 50 台' },
];

async function scrollDown() {
  await nextTick();
  chatBox.value?.scrollTo({ top: chatBox.value.scrollHeight });
}

async function send(text?: string) {
  const message = (text ?? input.value).trim();
  if (!message || sending.value) return;
  error.value = '';
  messages.value.push({ role: 'user', text: message, mode: mode.value });
  sending.value = true;
  await scrollDown();
  try {
    if (mode.value === 'chat') {
      const res = await api.chat(message);
      messages.value.push({
        role: 'assistant', text: res.answer, mode: 'chat', chat: res,
      });
    } else {
      const res = await api.agentRun(message);
      messages.value.push({
        role: 'assistant', text: res.reply, mode: 'agent', agent: res,
      });
    }
  } catch (e) {
    error.value = e instanceof Error ? e.message : '送出失敗';
  } finally {
    sending.value = false;
    await scrollDown();
  }
}

function usePrompt(p: (typeof quickPrompts)[number]) {
  mode.value = p.mode;
  input.value = p.text;
  void send(p.text);
}

// NL2SQL 小區塊
const sqlQuestion = ref('上個月哪個據點缺貨最嚴重？');
const sqlResult = ref<Nl2SqlResponse | null>(null);
const sqlLoading = ref(false);
const sqlError = ref('');

async function generateSql() {
  sqlLoading.value = true;
  sqlError.value = '';
  try {
    sqlResult.value = await api.nl2sqlGenerate(sqlQuestion.value);
  } catch (e) {
    sqlError.value = e instanceof Error ? e.message : '產生失敗';
  } finally {
    sqlLoading.value = false;
  }
}
</script>

<template>
  <section>
    <div class="page-head"><h2>AI 助理</h2></div>

    <div class="panel">
      <div class="mode-row">
        <div class="segmented" role="tablist" aria-label="助理模式">
          <button
            type="button" :class="{ active: mode === 'chat' }"
            @click="mode = 'chat'"
          >
            知識問答（RAG）
          </button>
          <button
            type="button" :class="{ active: mode === 'agent' }"
            @click="mode = 'agent'"
          >
            Agent 工具呼叫
          </button>
        </div>
        <span class="muted small">
          RAG 嚴格模式：查無拒答轉人工；Agent 寫入只建待核准工單。
        </span>
      </div>

      <div class="quick-row">
        <button
          v-for="p in quickPrompts" :key="p.label" type="button"
          class="chip" :disabled="sending" @click="usePrompt(p)"
        >
          {{ p.label }}
        </button>
      </div>

      <div ref="chatBox" class="chat-box">
        <p v-if="messages.length === 0" class="muted">
          尚無對話，點上方範例或直接輸入。試試「保固期多久？」與查無資料的問題，
          比較附來源回答與拒答轉人工的差別。
        </p>
        <div
          v-for="(m, i) in messages" :key="i"
          class="msg" :class="m.role"
        >
          <div class="bubble">
            <p>{{ m.text }}</p>
            <div v-if="m.chat" class="meta">
              <span
                v-if="m.chat.action === 'handoff'"
                class="badge danger"
              >
                已轉人工（{{ m.chat.reason }}）
              </span>
              <span v-else class="badge ok">附來源回答</span>
              <span
                v-for="s in m.chat.sources" :key="s.id" class="badge"
              >
                {{ s.id }} {{ s.title }}
              </span>
              <span class="badge muted-badge">provider：{{ m.chat.provider }}</span>
            </div>
            <div v-if="m.agent" class="meta">
              <span class="badge">
                工具：{{ m.agent.tool ?? '無（一般問答）' }}
              </span>
            </div>
            <JsonView
              v-if="m.chat || m.agent"
              :data="m.chat ?? m.agent"
              title="原始回應"
            />
          </div>
        </div>
        <p v-if="sending" class="muted small">處理中…</p>
      </div>

      <p v-if="error" class="banner error">{{ error }}</p>

      <form class="send-row" @submit.prevent="send()">
        <input
          v-model="input"
          :placeholder="mode === 'chat' ? '輸入知識問題…' : '輸入指令，例如：幫 SKU-001 建補貨單 50 台'"
        />
        <button type="submit" class="btn primary" :disabled="sending || !input.trim()">
          送出
        </button>
      </form>
    </div>

    <div class="panel">
      <h3>自然語言查數（NL2SQL）</h3>
      <p class="muted small">
        產生的 SQL 先過唯讀驗證器：只准 SELECT、表白名單、擋多語句與危險關鍵字。
      </p>
      <form class="send-row" @submit.prevent="generateSql">
        <input v-model="sqlQuestion" />
        <button type="submit" class="btn primary" :disabled="sqlLoading">
          {{ sqlLoading ? '產生中…' : '產生 SQL' }}
        </button>
      </form>
      <p v-if="sqlError" class="banner error">{{ sqlError }}</p>
      <div v-if="sqlResult" class="sql-result">
        <p>
          <span class="badge" :class="sqlResult.valid ? 'ok' : 'danger'">
            {{ sqlResult.valid ? '驗證通過（唯讀）' : '驗證未通過' }}
          </span>
          <span v-if="sqlResult.generator" class="badge muted-badge">
            {{ sqlResult.generator }}
          </span>
          <span v-for="t in sqlResult.tables" :key="t" class="badge">表：{{ t }}</span>
        </p>
        <pre v-if="sqlResult.sql" class="sql">{{ sqlResult.sql }}</pre>
        <ul v-if="sqlResult.reasons.length" class="reasons">
          <li v-for="r in sqlResult.reasons" :key="r">{{ r }}</li>
        </ul>
      </div>
    </div>
  </section>
</template>

<style scoped>
.mode-row, .quick-row, .send-row {
  display: flex;
  gap: 0.6rem;
  align-items: center;
  flex-wrap: wrap;
}
.mode-row { justify-content: space-between; margin-bottom: 0.75rem; }
.segmented {
  display: inline-flex;
  border: 1px solid #cbd5e1;
  border-radius: 8px;
  overflow: hidden;
}
.segmented button {
  border: none;
  background: #f8fafc;
  padding: 0.5rem 0.9rem;
  cursor: pointer;
  font-size: 0.95rem;
}
.segmented button.active { background: #2563eb; color: #fff; }
.quick-row { margin-bottom: 0.75rem; }
.chip {
  border: 1px solid #cbd5e1;
  background: #fff;
  border-radius: 999px;
  padding: 0.3rem 0.8rem;
  cursor: pointer;
  font-size: 0.88rem;
}
.chip:hover:not(:disabled) { border-color: #2563eb; color: #2563eb; }
.chat-box {
  border: 1px solid #e2e8f0;
  border-radius: 10px;
  padding: 1rem;
  min-height: 240px;
  max-height: 480px;
  overflow-y: auto;
  background: #f8fafc;
  margin-bottom: 0.75rem;
}
.msg { display: flex; margin: 0.5rem 0; }
.msg.user { justify-content: flex-end; }
.bubble {
  max-width: 78%;
  padding: 0.65rem 0.9rem;
  border-radius: 12px;
  background: #fff;
  border: 1px solid #e2e8f0;
}
.msg.user .bubble { background: #2563eb; color: #fff; border-color: #2563eb; }
.bubble p { margin: 0; white-space: pre-wrap; }
.meta { display: flex; gap: 0.4rem; flex-wrap: wrap; margin-top: 0.5rem; }
.badge {
  font-size: 0.78rem;
  background: #e0e7ff;
  color: #3730a3;
  border-radius: 999px;
  padding: 0.15rem 0.6rem;
}
.badge.ok { background: #dcfce7; color: #166534; }
.badge.danger { background: #fee2e2; color: #991b1b; }
.badge.muted-badge { background: #e2e8f0; color: #475569; }
.send-row input { flex: 1; min-width: 220px; }
.sql {
  background: #0f172a;
  color: #e2e8f0;
  padding: 0.85rem;
  border-radius: 8px;
  overflow: auto;
  font-size: 0.85rem;
}
.reasons { color: #991b1b; }
</style>

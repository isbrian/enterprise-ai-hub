<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';
import { api } from './api';
import type { Health } from './types';
import DashboardView from './views/DashboardView.vue';
import PredictView from './views/PredictView.vue';
import AssistantView from './views/AssistantView.vue';
import TicketsView from './views/TicketsView.vue';
import EtlExtractView from './views/EtlExtractView.vue';

// 手寫 hash 切換五頁（不引入 vue-router，減少相依；
// demo 講稿順序：儀表板 → 預測 → AI 助理 → 工單 → ETL/抽取）。
const pages = [
  { hash: 'dashboard', label: '儀表板', component: DashboardView },
  { hash: 'predict', label: '需求預測', component: PredictView },
  { hash: 'assistant', label: 'AI 助理', component: AssistantView },
  { hash: 'tickets', label: '待核准工單', component: TicketsView },
  { hash: 'etl', label: 'ETL / 文件抽取', component: EtlExtractView },
] as const;

type PageHash = (typeof pages)[number]['hash'];

function pageFromHash(): PageHash {
  const raw = window.location.hash.replace('#/', '').replace('#', '');
  const found = pages.find((p) => p.hash === raw);
  return found ? found.hash : 'dashboard';
}

const current = ref<PageHash>(pageFromHash());
const currentComponent = computed(
  () => pages.find((p) => p.hash === current.value)?.component ?? DashboardView,
);

const health = ref<Health | null>(null);
const healthError = ref(false);

const llmBadge = computed<{ text: string; warn: boolean }>(() => {
  if (healthError.value) {
    return { text: 'LLM 狀態未連線', warn: true };
  }
  if (!health.value) {
    return { text: 'LLM 狀態載入中…', warn: false };
  }
  if (health.value.llm_degraded) {
    return {
      text: `LLM 降級中：${health.value.llm_degrade_reason || '降級運作中'}`,
      warn: true,
    };
  }
  if (health.value.llm_provider === 'mock') {
    return { text: 'LLM mock 模式（正式目標 Azure OpenAI）', warn: false };
  }
  return { text: `LLM：${health.value.llm_provider}`, warn: false };
});

async function loadHealth() {
  try {
    health.value = await api.health();
    healthError.value = false;
  } catch {
    healthError.value = true;
  }
}

function onHashChange() {
  current.value = pageFromHash();
}

onMounted(() => {
  window.addEventListener('hashchange', onHashChange);
  void loadHealth();
});
onBeforeUnmount(() => window.removeEventListener('hashchange', onHashChange));
</script>

<template>
  <div class="layout">
    <aside class="sidebar">
      <div class="brand">
        <div class="brand-title">企業營運智慧中台</div>
        <div class="brand-sub">Enterprise AI Hub</div>
      </div>
      <nav>
        <a
          v-for="p in pages"
          :key="p.hash"
          :href="`#/${p.hash}`"
          :class="{ active: current === p.hash }"
        >
          {{ p.label }}
        </a>
      </nav>
      <div class="sidebar-foot">
        <a href="/static/legacy-demo.html">舊系統嵌入 demo</a>
        <a href="/static/admin.html">骨架後台（備援）</a>
      </div>
    </aside>

    <main class="content">
      <header class="topbar">
        <span class="badge warn">合成資料 demo</span>
        <span class="badge" :class="{ warn: llmBadge.warn }">{{ llmBadge.text }}</span>
        <span class="badge">寫入動作需人工核准</span>
      </header>
      <component :is="currentComponent" />
    </main>
  </div>
</template>

<style scoped>
.layout { display: flex; min-height: 100vh; }
.sidebar {
  width: 230px;
  flex-shrink: 0;
  background: #0f172a;
  color: #e2e8f0;
  display: flex;
  flex-direction: column;
  padding: 1.25rem 1rem;
  position: sticky;
  top: 0;
  height: 100vh;
}
.brand { margin-bottom: 1.75rem; }
.brand-title { font-size: 1.12rem; font-weight: 700; color: #fff; }
.brand-sub { color: #94a3b8; font-size: 0.82rem; margin-top: 0.2rem; }
nav { display: flex; flex-direction: column; gap: 0.3rem; }
nav a {
  color: #cbd5e1;
  text-decoration: none;
  padding: 0.6rem 0.8rem;
  border-radius: 8px;
  font-size: 0.98rem;
}
nav a:hover { background: #1e293b; color: #fff; }
nav a.active { background: #2563eb; color: #fff; }
.sidebar-foot {
  margin-top: auto;
  display: flex;
  flex-direction: column;
  gap: 0.45rem;
  border-top: 1px solid #1e293b;
  padding-top: 1rem;
}
.sidebar-foot a { color: #94a3b8; font-size: 0.85rem; text-decoration: none; }
.sidebar-foot a:hover { color: #e2e8f0; }

.content {
  flex: 1;
  min-width: 0;
  padding: 1.25rem 1.75rem 2.5rem;
  max-width: 1180px;
}
.topbar {
  display: flex;
  gap: 0.5rem;
  flex-wrap: wrap;
  margin-bottom: 1.25rem;
}
.badge {
  font-size: 0.8rem;
  background: #e0e7ff;
  color: #3730a3;
  border-radius: 999px;
  padding: 0.22rem 0.7rem;
}
.badge.warn { background: #fef3c7; color: #92400e; }

@media (max-width: 820px) {
  .layout { flex-direction: column; }
  .sidebar {
    width: 100%;
    height: auto;
    position: static;
  }
  nav { flex-direction: row; flex-wrap: wrap; }
  .sidebar-foot { flex-direction: row; gap: 1rem; }
  .content { padding: 1rem; }
}
</style>

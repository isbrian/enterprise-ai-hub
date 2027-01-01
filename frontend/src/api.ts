// API client 封裝：統一錯誤格式解析（後端 {error:{code,message,request_id}}）
// 與網路錯誤訊息，讓各頁面只處理成功資料與 ApiError.message。
import type {
  AgentResponse,
  ChatResponse,
  DemandForecast,
  ExtractQueueItem,
  ExtractResponse,
  Health,
  ImportReport,
  Nl2SqlResponse,
  StockoutRiskResponse,
  Ticket,
  TicketsResponse,
} from './types';

export class ApiError extends Error {
  status: number;
  requestId: string;

  constructor(message: string, status = 0, requestId = '') {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.requestId = requestId;
  }
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      headers: { 'Content-Type': 'application/json' },
      ...options,
    });
  } catch {
    throw new ApiError(
      '連不上後端服務，請確認 docker compose 或 uvicorn 已啟動（:8000）。',
    );
  }
  const requestId = res.headers.get('X-Request-Id') ?? '';
  let body: unknown = null;
  try {
    body = await res.json();
  } catch {
    // 非 JSON 回應（例如代理錯誤頁）走下方統一錯誤
  }
  if (!res.ok) {
    const err = (body as { error?: { message?: string; request_id?: string } } | null)
      ?.error;
    throw new ApiError(
      err?.message ?? `請求失敗（HTTP ${res.status}）`,
      res.status,
      err?.request_id ?? requestId,
    );
  }
  return body as T;
}

const post = <T>(path: string, payload: unknown): Promise<T> =>
  request<T>(path, { method: 'POST', body: JSON.stringify(payload) });

export const api = {
  health: () => request<Health>('/health'),

  predictDemand: (branch: string, sku: string, horizon: number) =>
    post<DemandForecast>('/predict/demand', { branch, sku, horizon }),

  stockoutRisk: (branch: string, sku: string) =>
    post<StockoutRiskResponse>('/predict/stockout-risk', { branch, sku }),

  chat: (message: string) => post<ChatResponse>('/chat', { message }),

  agentRun: (message: string) =>
    post<AgentResponse>('/agent/run', { message }),

  nl2sqlGenerate: (message: string) =>
    post<Nl2SqlResponse>('/nl2sql/generate', { message }),

  nl2sqlValidate: (sql: string) =>
    post<Nl2SqlResponse>('/nl2sql/validate', { sql }),

  tickets: (status?: string) =>
    request<TicketsResponse>(
      status ? `/tickets?status=${encodeURIComponent(status)}` : '/tickets',
    ),

  approveTicket: (id: string) =>
    post<{ ticket: Ticket; applied: boolean; apply_detail: string }>(
      `/tickets/${encodeURIComponent(id)}/approve`,
      {},
    ),

  rejectTicket: (id: string) =>
    post<{ ticket: Ticket; applied: boolean }>(
      `/tickets/${encodeURIComponent(id)}/reject`,
      {},
    ),

  etlImport: (filename: string, kind: string, contentBase64: string) =>
    post<ImportReport>('/etl/import', {
      filename,
      kind,
      content_base64: contentBase64,
    }),

  etlJobs: () => request<{ jobs: ImportReport[] }>('/etl/jobs'),

  extractDocument: (docType: string, text: string) =>
    post<ExtractResponse>('/extract/document', { doc_type: docType, text }),

  extractQueue: () =>
    request<{ queue: ExtractQueueItem[] }>('/extract/queue'),
};

/** 文字轉 base64（UTF-8 安全），供內嵌範例匯入用。 */
export function textToBase64(text: string): string {
  const bytes = new TextEncoder().encode(text);
  let binary = '';
  bytes.forEach((b) => {
    binary += String.fromCharCode(b);
  });
  return btoa(binary);
}

/** 檔案轉 base64（上傳匯入用）。 */
export function fileToBase64(file: File): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('檔案讀取失敗'));
    reader.onload = () => {
      const result = String(reader.result ?? '');
      resolve(result.includes(',') ? result.split(',', 2)[1] : result);
    };
    reader.readAsDataURL(file);
  });
}

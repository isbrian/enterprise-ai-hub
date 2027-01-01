# 管理後台前端（Vue 3 + Vite + TypeScript）

企業營運智慧中台的正式管理後台，取代 `static/admin.html` 骨架定位
（骨架頁保留作備援）。Composition API + `<script setup>`，
不引入 UI 框架、圖表庫與 vue-router（手寫 CSS、SVG 圖表、hash 切換五頁），
程式碼可讀性優先。

## 頁面（對應 demo 講稿順序）

| Hash | 頁面 | 主要 API |
|---|---|---|
| `#/dashboard` | 儀表板（狀態卡＋評測靜態表） | `/health`、`/tickets`、`/etl/jobs`、`/extract/queue` |
| `#/predict` | 需求預測 SVG 折線圖＋缺貨風險卡 | `/predict/demand`、`/predict/stockout-risk` |
| `#/assistant` | RAG 聊天（附來源/拒答標示）、Agent、NL2SQL | `/chat`、`/agent/run`、`/nl2sql/generate` |
| `#/tickets` | 待核准工單核准/駁回＋稽核日誌 | `/tickets`、`/tickets/{id}/approve\|reject` |
| `#/etl` | ETL 匯入（範例＋上傳）、文件抽取、人工佇列 | `/etl/import`、`/extract/document`、`/extract/queue` |

## 開發模式

```bash
# 終端機 1：後端
uvicorn app.main:app --port 8000

# 終端機 2：前端（API 路徑由 vite proxy 轉到 :8000）
cd frontend
npm install
npm run dev        # http://localhost:5173/static/admin/
```

## 建置與部署

```bash
cd frontend
npm run build      # vue-tsc 型別檢查 + vite build
```

- Vite `base` 為 `/static/admin/`，產物輸出到 `../static/admin`
  （`emptyOutDir` 只清該目錄，不影響 static 其他檔案）。
- 產物 `static/admin/` 進版控並同步；`node_modules/` 不進版控。
- Docker multi-stage：node 階段 build frontend，python 階段複製產物，
  正式網址 `http://localhost:8000/static/admin/`。

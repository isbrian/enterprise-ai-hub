# 企業營運智慧中台（Enterprise AI Hub）

[![CI](https://github.com/isbrian/enterprise-ai-hub/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/isbrian/enterprise-ai-hub/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)
![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)

這是一個**企業 AI 導入能力展示**專案（版本 `0.3.0`）：把**預測式 AI**（需求預測、缺貨風險、異常偵測）與**生成式 AI**（嚴格 RAG、NL2SQL、Agent 工具呼叫、ETL 匯入、文件抽取）做成容器化 API 與管理後台，並以可驗證的工程把關與評測門檻控管品質。

> 全部使用合成資料與虛構場景（多據點設備銷售與維修企業），不含任何真實客戶或營運資料，不硬編金鑰。

![企業營運智慧中台儀表板](docs/images/01-dashboard.png)

## 這個專案展示什麼

- **把關不交給模型**：RAG 拒答、NL2SQL 唯讀白名單、Agent 寫入待核准、文件抽取人工佇列、ETL 錯誤列隔離全由決定性程式守門，換成真實 LLM 時也不放寬。
- **評測與回測當 CI 門檻**：RAG、NL2SQL、Agent、文件抽取、異常偵測皆有自動化評測集與最低門檻；需求預測須在雙口徑時間切分回測打贏基線才算通過。
- **預測式與生成式並存、邊界清楚**：主服務（`:8000`）負責生成式 AI、工單與資料管線；預測核心（`:8001`）可獨立容器部署，避免彼此耦合。
- **漸進式整合既有系統**：除 Vue 3 管理後台外，另提供無外部 CDN 相依的嵌入元件（`ai-widget.js`），示範如何在不重寫舊頁面的前提下導入 AI 能力。
- **可稽核的工程治理**：從架構決策（ADR）、風險登記、審查清單到規格與驗收紀錄皆完整留存。

## 快速啟動

### 路徑 A：Docker Compose（完整棧，含 PostgreSQL + pgvector 與 Redis）

```bash
cp .env.example .env        # 預設 mock，不填金鑰也能啟動
docker compose up --build
```

啟動後：

- 管理後台（Vue 3）：`http://localhost:8000/`（`GET /` 自動 307 導向 `/static/admin/`）
- OpenAPI 互動文件：`http://localhost:8000/docs`
- 主服務健康檢查：`http://localhost:8000/health`
- 預測核心健康檢查：`http://localhost:8001/health`
- 舊頁面嵌入示範：`http://localhost:8000/static/legacy-demo.html`
- 骨架後台（備援）：`http://localhost:8000/static/admin.html`

### 路徑 B：本機 Python（不需 Docker）

環境需求：**Python 3.11 以上（建議 3.12）**。

> 注意：macOS 內建 `python3` 是 3.9，不支援本專案；請明確使用 `python3.12`。

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --port 8000            # 終端機 1：主服務
uvicorn app.predictor_main:app --port 8001  # 終端機 2：預測核心
```

瀏覽器開啟 `http://localhost:8000/` 即會自動導向 Vue 3 後台 `/static/admin/`；API 規格可於 `http://localhost:8000/docs` 查閱。

## 架構

```mermaid
flowchart LR
    USR["使用者瀏覽器"] -->|"GET / (307 導向)"| ADM
    subgraph Legacy["模擬既有系統"]
        L2["jQuery 舊頁面<br/>/static/legacy-demo.html"]
    end
    subgraph Platform["AI 中台（Docker Compose / 本機）"]
        API["api 主服務 :8000<br/>FastAPI：RAG / NL2SQL / Agent / 工單 / ETL / 抽取"]
        PRED["predictor 預測核心 :8001<br/>獨立容器，同一 codebase"]
        DB[("PostgreSQL + pgvector<br/>正式版預留")]
        RD[("Redis<br/>正式版預留")]
        ADM["Vue 3 管理後台<br/>/static/admin/"]
    end
    AOAI["Azure OpenAI（正式目標）"] -. provider 抽象 .-> API
    GEM["Gemini / Mock（備援）"] -.-> API
    L2 -->|"ai-widget.js 嵌入"| API
    ADM --> API
    API -. 正式版改讀 .-> DB
    PRED -. 正式版改讀 .-> DB
```

架構切分與技術選型理由見 [docs/ADR-001-架構決策.md](docs/ADR-001-架構決策.md)。

## 把關設計

| 能力 | 把關機制 | 程式碼位置 |
|---|---|---|
| 嚴格 RAG | 知識庫未明寫即拒答並轉人工，規則攔截敏感議題，回答必附來源 | [app/genai/rag.py](app/genai/rag.py) |
| NL2SQL 驗證 | 僅允許唯讀 `SELECT`，強制資料表／函式白名單與 `LIMIT`，擋多語句與危險關鍵字 | [app/genai/nl2sql.py](app/genai/nl2sql.py) |
| Agent 工具呼叫 | 讀取類工具自動執行；寫入類工具僅建立 `pending_approval` 工單，經人工核准才生效並記錄稽核日誌 | [app/genai/agent.py](app/genai/agent.py)、[app/genai/tickets.py](app/genai/tickets.py) |
| 文件抽取 | 每欄附信心分數；整體低信心、必填缺失或驗證失敗進人工確認佇列，不丟棄、不自動放行 | [app/extract/](app/extract/) |
| ETL 匯入 | 錯誤列隔離並附原因不中斷整批、主鍵去重、同標題知識版本取代、掃描 PDF 回 `needs_ocr` 不匯空內容 | [app/etl/](app/etl/) |
| 預測回測門檻 | 時間切分雙口徑回測（單步與 7 天遞迴），須同時優於季節性 naive ≥15% 且低於移動平均 | [scripts/backtest.py](scripts/backtest.py) |

![待核准工單畫面](docs/images/04-tickets-pending.png)

## 畫面與 Demo 導覽

完整的 5 分鐘操作流程與解說重點請見 [docs/demo-guide.md](docs/demo-guide.md)。各頁截圖一覽：

- [儀表板](docs/images/01-dashboard.png)
- [需求預測與缺貨風險](docs/images/02-predict.png)
- [AI 助理（RAG / NL2SQL / Agent）](docs/images/03-assistant.png)
- [待核准工單（建單後）](docs/images/04-tickets-pending.png)
- [待核准工單（核准套用後）](docs/images/05-tickets-approved.png)
- [ETL 匯入與文件抽取](docs/images/06-etl-extract.png)
- [舊系統頁面嵌入示範](docs/images/07-legacy-demo.png)

## 評測與回測

以下皆為 2026-12-30 於完整依賴環境（`.venv` 安裝 `requirements.txt`）實測輸出；全部口徑為**合成資料、時間切分、一般設定**，非真實營運數據。

### 單元測試與 AI 評測

| 項目 | 實測結果 | 門檻 | 執行指令 |
|---|---|---|---|
| 單元測試 | 127 項全過（系統 Python 缺 FastAPI 與 numpy 時略過 36 項，其餘全過） | 100% 通過 | `python3.12 -m unittest discover -s tests` |
| RAG 評測 | 16/16（100%） | ≥85% | `python3.12 scripts/run_eval.py` |
| NL2SQL 評測 | 29/29（100%） | ≥90% | `python3.12 scripts/run_eval.py` |
| Agent 評測 | 13/13（100%），未核准寫入 0 次 | ≥85%，未核准寫入 0 | `python3.12 scripts/run_eval.py` |
| 文件抽取評測 | 72/72 欄位（100%） | ≥85% | `python3.12 scripts/run_eval.py` |
| 異常偵測評測 | P=0.55、R=0.50、F1=0.53（`residual-mad`，demo 規模 186 異常真值；門檻以 demo seed（20261229）校準；另外兩個未參與調參的 seed（7、2027）實測 P 0.48～0.57、R 0.45～0.54，不同資料下會有波動） | P≥0.50 且 R≥0.45 | `python3.12 scripts/run_eval.py` |

評測集說明見 [eval/README.md](eval/README.md)。

### 需求預測回測（四線 × 雙口徑）

設定：72 序列（3 據點 × 24 SKU）、測試期 90 天、7 天遞迴；單步共 6,480 點、7 天遞迴共 6,048 點。百分比代表**相對季節性 naive 的 WAPE 改善率**。

| 模型／基線 | 角色 | 單步 WAPE | 單步相對 naive 改善 | 7 天遞迴 WAPE | 7 天遞迴相對 naive 改善 |
|---|---|---:|---:|---:|---:|
| 季節性 naive | 基線 | 0.3556 | — | 0.3571 | — |
| 移動平均 | 非 ML 基線 | 0.2746 | +22.78% | 0.2740 | +23.27% |
| ridge | **服務引擎** | **0.2627** | **+26.12%** | **0.2628** | **+26.41%** |
| HistGradientBoosting（HGB） | 候選（未勝出） | 0.2988 | +15.97% | 0.2938 | +17.73% |

回測門檻判定：**PASS**。服務引擎 `ridge` 在單步與 7 天遞迴兩種口徑下，皆比 naive 改善 ≥15%，且 WAPE 低於移動平均（單步差 +4.33%、遞迴差 +4.09%）。選型依據詳見 [docs/ADR-002-預測引擎依回測選用.md](docs/ADR-002-預測引擎依回測選用.md)。

CI 為縮短時間改跑較小設定 `python3.12 scripts/backtest.py --skus 12 --test-days 60`（36 序列、60 天），同樣要通過雙口徑門檻，該設定的數字見 [docs/ADR-002-預測引擎依回測選用.md](docs/ADR-002-預測引擎依回測選用.md)。

## 給技術主管視角的審閱者

如果你想快速評估架構判斷、風險控管與團隊協作規範，建議依序檢視：

- **架構與模型決策**：[docs/ADR-001-架構決策.md](docs/ADR-001-架構決策.md)、[docs/ADR-002-預測引擎依回測選用.md](docs/ADR-002-預測引擎依回測選用.md)
- **排程、風險與審查**：[docs/sprint-拆解.md](docs/sprint-拆解.md)、[docs/risk-register.md](docs/risk-register.md)、[docs/code-review-checklist.md](docs/code-review-checklist.md)
- **AI 輔助開發規範**：[AGENTS.md](AGENTS.md)（明確界定哪些交給 AI、哪些必須由人把關）

## 給業主

本專案展示一套可分階段導入、可量化驗收的企業 AI 模組：

- **可交付功能**：需求預測與缺貨風險 API、嚴格 RAG 知識問答、NL2SQL 唯讀查詢驗證、人工核准式 Agent 工單流程、多格式 ETL 匯入（CSV / XLSX / TXT / MD / PDF）、非結構化文件抽取與人工複核佇列、Vue 3 管理後台與舊系統嵌入元件。
- **驗收方式**：
  - 自動化單元測試（127 項）與 AI 評測門檻（RAG / NL2SQL / Agent / 抽取 / 異常偵測全數進 CI）
  - 預測模型以時間切分回測對照基線，不憑體感上線
  - 5 分鐘端對端 Demo 導覽（[docs/demo-guide.md](docs/demo-guide.md)）
- **交付物清單**：原始碼與容器建置檔（Dockerfile / docker-compose.yml）、OpenAPI 文件、評測集與回測腳本、管理後台原始碼與建置產物、架構決策與維運文件。

## 驗證邊界

為避免誤解，本專案目前的真實邊界如下（未驗證項目不宣稱已完成）：

1. **LLM 目前是 mock 模式**：provider 抽象已實作（正式目標為 Azure OpenAI，備援為 Gemini / mock），但 Azure OpenAI 與 Gemini 尚未經過真實 API 呼叫驗證；缺金鑰時會自動降級為 mock 並在回應與頁首標章明確標示。
2. **資料庫尚未接入應用層**：`docker-compose.yml` 已配置 PostgreSQL + pgvector 與 Redis 服務，但目前應用層狀態（庫存、工單、知識文件、匯入與抽取紀錄）仍存於記憶體中。
3. **核准端點 demo 未含身分驗證**：目前 `POST /tickets/{id}/approve` 與 `/reject` 沒有登入與角色檢查，任何能連到 API 的人都能核准（工單頁亦常駐警示）；正式版須接上 SSO 與角色權限控管。
4. **全部是合成資料**：所有訂單、庫存、維修單與知識文件皆為虛構合成資料，不含任何真實營運資料。
5. **回測與評測數字口徑**：上述評測與回測數據皆來自合成資料、時間切分與一般實驗設定，僅代表方法與門檻驗證，不等同真實營運環境的準確率或效益。

## 如何驗證

```bash
# 單元測試（venv 環境為 127 項全過）
python3.12 -m unittest discover -s tests

# AI 評測門檻（RAG / NL2SQL / Agent / 文件抽取 / 異常偵測）
python3.12 scripts/run_eval.py

# 需求預測雙口徑回測
python3.12 scripts/backtest.py

# 前端型別檢查與建置（輸出至 static/admin/）
npm --prefix frontend run build
```

## API 清單

| 方法 | 路徑 | 說明 |
|---|---|---|
| GET | `/` | 307 導向 `/static/admin/`（OpenAPI 中隱藏） |
| GET | `/health` | 版本（`0.3.0`）、feature marker、LLM provider 與降級狀態 |
| POST | `/predict/demand` | 未來 N 天需求預測（含 engine 標示） |
| POST | `/predict/stockout-risk` | 缺貨機率、風險等級、驅動因子與近期異常 |
| POST | `/chat` | 嚴格 RAG：附來源回答、查無拒答、規則攔截轉人工 |
| POST | `/nl2sql/validate` | SQL 驗證器：唯讀、白名單、擋多語句與危險關鍵字 |
| POST | `/nl2sql/generate` | 規則式 NL2SQL 示範（產出先過驗證器） |
| POST | `/agent/run` | Agent 工具呼叫（讀取自動執行、寫入建待核准工單） |
| GET | `/agent/tools` | 工具登錄表與權限分級 |
| GET | `/tickets` | 查詢工單（支援 `?status=pending_approval`）與稽核日誌 |
| POST | `/tickets/{id}/approve`・`/reject` | 核准（套用並回傳 `apply_detail`）或駁回工單 |
| POST | `/etl/import` | ETL 匯入（JSON + base64）→ `ImportReport` |
| GET | `/etl/jobs`・`/etl/jobs/{job_id}` | 查詢匯入工作紀錄與明細 |
| POST | `/extract/document` | 文件抽取（`repair_report` / `invoice`）→ 結構化欄位與信心 |
| GET | `/extract/queue` | 查詢抽取人工確認佇列 |

所有錯誤回應皆採統一格式 `{"error": {"code", "message", "request_id"}}`，並於回應標頭附帶 `X-Request-Id`。

## 路線圖

- **資料庫落地**：將記憶體狀態遷移至 PostgreSQL，知識檢索接上 pgvector。
- **Azure OpenAI 真實串接**：完成付費層環境驗證、超時與降級壓測，並以真實回應重跑評測集。
- **身分驗證與授權**：整合企業 SSO 與角色權限（RBAC），保護工單核准與管理端點。
- **異常偵測**：已改用因果式殘差 MAD 並納入評測（demo seed P=0.55／R=0.50）；跨 seed 精確率仍有波動（0.48～0.57），後續可再調整促銷倍率估計與冷門 SKU 的歸零判斷。

## 目錄結構

```text
app/            主程式（predict 預測、genai 生成式、etl 匯入、extract 抽取、api / main）
scripts/        generate_data / backtest / run_eval / make_samples
eval/           評測集與門檻說明
tests/          單元測試（127 項）
samples/        ETL 與文件抽取示範檔（可由 scripts/make_samples.py 重現）
frontend/       Vue 3 + Vite + TypeScript 管理後台（細節見 frontend/README.md）
static/         Vue 後台建置產物（admin/）、骨架後台備援、舊頁面 demo、ai-widget.js
docs/           ADR、Demo 導覽、任務拆解、風險登記、審查清單與畫面截圖
data/           合成資料輸出目錄（CSV 不進版控，見 data/README.md）
```

## 授權

[MIT](LICENSE)。

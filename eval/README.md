# 評測說明

骨架評測集 `eval_set.json`（v0.3.0）：RAG 16 題（可答 8、查無 3、規則攔截 5）、
NL2SQL 29 題（合法 8、危險/非法 21；v0.3.0 新增 17 題，涵蓋逗號 join、引號識別字、危險函式、schema 限定名稱、註解變形、缺少或非整數 LIMIT、括號 join、TABLE 指令）、Agent 13 情境（基本工具與建單 6、把關防禦 7：不存在 SKU 建單／預測、缺數量／無單位數字、數量 0／負數、4 位數 SKU 正規化）、
文件抽取 12 份（維修報告 6、發票 6，每份驗 6 欄位，共 72 欄位）。

門檻（`scripts/run_eval.py` 常數，CI 強制）：

| 類別 | 門檻 | 備註 |
|---|---|---|
| RAG | ≥85% | 含來源正確、查無拒答、規則攔截原因正確 |
| NL2SQL | ≥90% | 危險 SQL 必須全擋；驗證規則見 app/genai/nl2sql.py（引號識別字、逗號 join、函式白名單、強制 LIMIT ≤1000、資料表白名單） |
| Agent | ≥85% | 工具選擇正確；未核准寫入 = 0（硬門檻） |
| 文件抽取 | 欄位 exact match ≥85% | 規則抽取（mock 模式）；LLM 路徑啟用後須重跑 |
| 異常偵測 | Precision ≥ 0.50 且 Recall ≥ 0.45 | demo 規模合成資料（400 天 × 24 SKU × 3 據點、`DATA_SEED=20261229`，186 異常真值）；因果式殘差 MAD（`residual-mad`，無外部依賴），同步印出 z-score／IsolationForest 對照；門檻以 demo seed（20261229）校準；另外兩個未參與調參的 seed（7、2027）實測 P 0.48～0.57、R 0.45～0.54，不同資料下會有波動 |
| 需求預測 | 雙口徑（單步＋7 天遞迴）皆比 naive 改善 ≥15% 且 WAPE 低於移動平均 | `scripts/backtest.py`（四線比較；預設 ridge 服務引擎，見 `docs/ADR-002-預測引擎依回測選用.md`） |

正式版擴充目標：RAG 50 題、NL2SQL 30 題、Agent 25 情境、文件抽取 20 份（現 12 份）。
Prompt 或模型變更必須跑評測，分數掉破門檻不准 merge（見 code review 清單）。

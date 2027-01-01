# AGENTS.md — AI 輔助開發規範

本專案使用 AI 編程工具輔助開發。這份文件是給 AI 與人類開發者共同遵守的專案規範，讓 AI 產出的程式碼符合團隊標準，而不是每次重新猜。專案全貌、架構與 API 見 `README.md`；本機若有 `docs/private/AI-HANDOFF.md`（私有交接檔，不進版控）請先讀。

## 專案邊界（不可違反）

- 全部合成資料、虛構場景。**不得**把 mock／合成／降級路徑數字寫成真實營運成果；未驗證項目（Azure OpenAI 真實呼叫、DB 落地、漂移監測）不得宣稱完成，目標值與實測值分開標。預測引擎：ridge 是依回測選定的服務引擎，HistGradientBoosting 是已實測但未勝出的候選，見 `docs/ADR-002-預測引擎依回測選用.md`。
- LLM 目前 mock，provider 抽象在 `app/genai/providers.py`（azure_openai 正式目標、gemini／mock 備援，缺 key 降級並標示）。金鑰只放本機 `.env`，不硬編、不進版控、不貼聊天。
- 不新增會把資料送出本機的整合，除非任務明確要求；接真實資料前先確認供應商資料使用條款，正式環境用付費層。

## 把關規則（核心設計）

- 嚴格 RAG：知識庫沒明寫就拒答／轉人工，不推論；回答必附來源（`app/genai/rag.py`）。
- NL2SQL：產出先過唯讀白名單驗證器，擋多語句與危險關鍵字（`app/genai/nl2sql.py`）。
- Agent：讀取工具自動執行，寫入工具只建 `pending_approval` 工單，人工核准才生效，全程稽核日誌（`app/genai/agent.py`、`tickets.py`）。未核准寫入次數必須為 0，評測門檻守著。
- 文件抽取：每欄附信心分數；低信心／必填缺失／驗證失敗進人工佇列，不丟棄、不自動修正放行（`app/extract/`）。
- ETL：錯誤列隔離不中斷整批、主鍵去重、同標題知識版本取代、掃描 PDF 回 `needs_ocr` 不匯空內容（`app/etl/`）。XLSX 必須同時支援 sharedStrings 與 inlineStr 兩條解析路徑。
- 預測：時間切分回測；服務引擎必須在單步與 7 天遞迴兩種口徑下，都比 naive 改善 ≥15% 且 WAPE 低於移動平均才算過（`scripts/backtest.py` 門檻，見 ADR-002）；回應標示 engine，降級路徑（缺 numpy、歷史不足、HGB 不可用）在 engine 字串註明原因。
- 換真實 LLM／資料庫時，上述把關一律保留，不因模型變強而放寬。

## AI 協作分工

適合交給 AI：樣板程式碼、測試與評測案例草稿、重構（改名／抽函式）、文件初稿、型別補齊。
不交給 AI 自行決定：架構切分、把關門檻、權限與核准模型、對外宣稱的數字。這些由人決定，AI 執行並說明理由。

## Review Checklist（人類審 AI 產碼時逐項看）

- [ ] 把關有沒有被繞過或放寬（RAG 拒答、NL2SQL 白名單、Agent 核准、抽取佇列）？
- [ ] 新邏輯有沒有單元測試與評測案例？評測門檻還守得住嗎？
- [ ] mock／降級／未驗證標示還在嗎？數字口徑（合成、lab、降級路徑）有沒有寫清楚？
- [ ] 錯誤處理是否隔離不中斷（ETL 壞列、抽取失敗降級）並留下可查紀錄？
- [ ] 文件（README／ADR，以及本機私有交接檔）是否同步更新？
- [ ] 同步到 Mac 的檔案權限是否讓非 root 容器讀得到？`.env` 是否保留未動？

## 驗證指令（交付前必跑）

```bash
python3.12 -m unittest discover -s tests -v
python3.12 scripts/run_eval.py
# 動到前端再加：
cd frontend && npm run build
```

交付方式：在本 repo 從 `develop` 開 `feature/` 分支修改並 commit；`.env` 只留本機，不進版控、不打包 zip。

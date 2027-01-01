# Code Review 檢查清單與開發規範（一頁）

## 一般
- [ ] 變更範圍單一、PR 描述寫明動機與驗證方式
- [ ] 測試涵蓋新邏輯；`python -m unittest discover -s tests` 全過
- [ ] 無硬編金鑰/真實資料；設定走環境變數，.env 不進版控
- [ ] 錯誤格式統一、log 帶 request-id、不吞例外
- [ ] 文件（README/ADR/API）同步更新

## AI 程式碼額外檢查
- [ ] Prompt 變更：附評測前後分數（`scripts/run_eval.py`），掉破門檻不 merge
- [ ] 模型/特徵變更：附回測報告（`scripts/backtest.py`），與 baseline 比較照實寫
- [ ] 降級路徑明確標示（engine/provider degraded），不假裝跑了正式模型
- [ ] 把關邏輯（拒答、SQL 驗證、待核准）不因「模型變聰明」而放寬
- [ ] 新增工具：權限分級已登錄，寫入類一律待核准
- [ ] 成本影響：token 量、模型路由、快取是否合理

## 分支與交付
- main 保護、PR 至少一人 review；CI（compile/unittest/eval）綠燈才 merge
- 版本與 feature marker 同步更新（app/config.py），/health 可驗證部署版本

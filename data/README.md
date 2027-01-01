# 合成資料

CSV 不進版控（.gitignore 排除），用產生器重現（固定種子 20261229）：

```bash
python3.12 scripts/generate_data.py                    # 2 年、3 據點、80 SKU
python3.12 scripts/generate_data.py --days 180 --skus 12
```

輸出：`demand_daily.csv`、`inventory_daily.csv`、`repair_tickets.csv`。
全部合成資料，虛構場景。

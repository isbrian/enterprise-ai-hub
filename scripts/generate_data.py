#!/usr/bin/env python3
"""產生合成資料 CSV 到 data/（固定種子可重現）。

用法：
  python3.12 scripts/generate_data.py                 # 預設 2 年、3 據點、80 SKU
  python3.12 scripts/generate_data.py --days 180 --skus 12 --out data
"""

from __future__ import annotations

import argparse
import csv
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import DATA_SEED
from app.synthetic import generate


def write_csv(path: Path, rows: list[dict]) -> None:
    if not rows:
        return
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="合成資料產生器")
    parser.add_argument("--seed", type=int, default=DATA_SEED)
    parser.add_argument("--days", type=int, default=730)
    parser.add_argument("--skus", type=int, default=80)
    parser.add_argument("--out", default="data")
    args = parser.parse_args()

    data = generate(seed=args.seed, days=args.days, sku_count=args.skus)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    write_csv(out / "demand_daily.csv", data.demand)
    write_csv(out / "inventory_daily.csv", data.inventory)
    write_csv(out / "repair_tickets.csv", data.tickets)
    print(f"seed={args.seed} days={args.days} skus={args.skus}")
    print(f"demand_daily.csv     {len(data.demand):>8,} rows")
    print(f"inventory_daily.csv  {len(data.inventory):>8,} rows")
    print(f"repair_tickets.csv   {len(data.tickets):>8,} rows")
    print(f"輸出目錄：{out.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

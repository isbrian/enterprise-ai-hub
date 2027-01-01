"""需求預測模型。

引擎選用（依 docs/ADR-002-預測引擎依回測選用.md）：
- 服務引擎（預設）：numpy ridge 回歸（FORECAST_ENGINE=ridge），依回測在單步與
  7 天遞迴兩種口徑皆勝出。
- 候選模型：scikit-learn HistGradientBoostingRegressor（FORECAST_ENGINE=hgb），
  已實測但未勝出，保留作為可切換候選。
- 非 ML 基線：季節性移動平均（FORECAST_ENGINE=ma）。
- 降級路徑：缺 numpy、缺 sklearn、歷史資料不足或未知設定時皆安全降級，不拋例外，
  並在 engine 欄位明確註明原因。

特徵定義（FEATURES）：
- lag1/lag7/lag14/lag28：1/7/14/28 天前需求（log1p）
- roll7/roll28：近 7/28 天平均（log1p）
- dow_sin/dow_cos：星期幾的週期編碼
- is_promo：促銷日旗標（已知行事曆，預測時可知）
- trend：時間索引（捕捉長期趨勢）
目標：log1p(當日需求)，預測後 expm1 還原並截斷為非負。
"""

from __future__ import annotations

import math
import os
from datetime import date, timedelta

from app.config import MODEL_VERSION

FEATURES = [
    "lag1", "lag7", "lag14", "lag28", "roll7", "roll28",
    "dow_sin", "dow_cos", "is_promo", "trend",
]
MIN_HISTORY = 35


def _features(history: list[float], target_date: date, is_promo: bool, t_index: int) -> list[float]:
    def lag(k: int) -> float:
        return math.log1p(history[-k]) if len(history) >= k else math.log1p(history[-1] if history else 0.0)

    def roll(k: int) -> float:
        window = history[-k:] if history else [0.0]
        return math.log1p(sum(window) / len(window))

    dow = target_date.weekday()
    return [
        lag(1), lag(7), lag(14), lag(28), roll(7), roll(28),
        math.sin(math.tau * dow / 7), math.cos(math.tau * dow / 7),
        1.0 if is_promo else 0.0, t_index / 365.0,
    ]


def build_training_rows(
    dates: list[date], qty: list[float], promo: list[bool]
) -> tuple[list[list[float]], list[float]]:
    X, y = [], []
    for t in range(MIN_HISTORY, len(qty)):
        X.append(_features(qty[:t], dates[t], promo[t], t))
        y.append(math.log1p(qty[t]))
    return X, y


class DemandModel:
    """單一 SKU×據點序列的預測模型（骨架版：逐序列訓練）。"""

    def __init__(self) -> None:
        self.engine = "unfitted"
        self.version = MODEL_VERSION
        self._model = None
        self._coef: list[float] | None = None
        self._intercept = 0.0

    def _fit_ridge(self, np, X: list[list[float]], y: list[float]) -> None:
        Xa = np.array(X, dtype=float)
        ya = np.array(y, dtype=float)
        # 標準化後 ridge（lambda=1.0），截距不懲罰
        mu, sd = Xa.mean(axis=0), Xa.std(axis=0) + 1e-9
        Xs = (Xa - mu) / sd
        A = Xs.T @ Xs + 1.0 * np.eye(Xs.shape[1])
        w = np.linalg.solve(A, Xs.T @ (ya - ya.mean()))
        self._coef = (w / sd).tolist()
        self._intercept = float(ya.mean() - sum(c * m for c, m in zip(self._coef, mu)))

    def fit(
        self,
        dates: list[date],
        qty: list[float],
        promo: list[bool],
        engine: str | None = None,
    ) -> "DemandModel":
        self._model = None
        self._coef = None
        self._intercept = 0.0

        X, y = build_training_rows(dates, qty, promo)
        if len(X) < 30:
            self.engine = "fallback:seasonal-moving-average(insufficient-history)"
            return self

        raw_cfg = os.environ.get("FORECAST_ENGINE", "") if engine is None else engine
        requested = raw_cfg.strip().lower() or "ridge"

        if requested == "ma":
            self.engine = "baseline:seasonal-moving-average(configured)"
            return self

        try:
            import numpy as np
        except ImportError:
            self.engine = "fallback:seasonal-moving-average(no-numpy)"
            return self

        if requested == "hgb":
            try:
                from sklearn.ensemble import HistGradientBoostingRegressor

                self._model = HistGradientBoostingRegressor(
                    max_iter=220, learning_rate=0.06, max_depth=None,
                    min_samples_leaf=10, random_state=20261229,
                )
                self._model.fit(X, y)
                self.engine = "sklearn:HistGradientBoostingRegressor(candidate)"
                return self
            except ImportError:
                self._fit_ridge(np, X, y)
                self.engine = "numpy:ridge(hgb-unavailable)"
                return self

        self._fit_ridge(np, X, y)
        if requested == "ridge":
            self.engine = "numpy:ridge"
        else:
            self.engine = "numpy:ridge(unknown-engine)"
        return self

    def predict_one(self, history: list[float], target_date: date, is_promo: bool, t_index: int) -> float:
        if self._model is not None:
            x = [_features(history, target_date, is_promo, t_index)]
            return max(0.0, math.expm1(float(self._model.predict(x)[0])))
        if self._coef is not None:
            x = _features(history, target_date, is_promo, t_index)
            return max(0.0, math.expm1(self._intercept + sum(c * v for c, v in zip(self._coef, x))))
        window = history[-28:] if history else [0.0]
        same_dow = [history[-k] for k in (7, 14, 21, 28) if len(history) >= k]
        base = sum(same_dow) / len(same_dow) if same_dow else sum(window) / len(window)
        return max(0.0, base * (1.8 if is_promo else 1.0))

    def forecast(
        self, dates: list[date], qty: list[float], promo: list[bool], horizon: int
    ) -> list[dict]:
        """遞迴多步預測；未來促銷日依已知行事曆（每月 1/15 日）判定。"""
        from app.synthetic import is_promo_day

        history = list(qty)
        out = []
        last = dates[-1] if dates else date.today()
        for h in range(1, horizon + 1):
            d = last + timedelta(days=h)
            p = is_promo_day(d)
            value = self.predict_one(history, d, p, len(qty) + h - 1)
            out.append({"date": d.isoformat(), "qty": round(value, 2), "is_promo": p})
            history.append(value)
        return out

"""預測核心測試：baseline、WAPE、引擎選擇與降級標示、回測門檻、風險評分、異常偵測。"""

import os
import sys
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.predict.anomaly import residual_anomalies, zscore_anomalies
from app.predict.baseline import seasonal_naive_forecast, seasonal_naive_one
from app.predict.metrics import wape
from app.predict.model import DemandModel
from app.predict.risk import stockout_risk
from app.synthetic import demand_series, generate
from scripts import backtest as backtest_script


def _has_module(name: str) -> bool:
    try:
        __import__(name)
        return True
    except ImportError:
        return False


HAS_NUMPY = _has_module("numpy")
HAS_SKLEARN = HAS_NUMPY and _has_module("sklearn.ensemble")


class TestBaseline(unittest.TestCase):
    def test_seasonal_naive_one(self):
        self.assertEqual(seasonal_naive_one([1, 2, 3, 4, 5, 6, 7, 8]), 2.0)

    def test_seasonal_naive_short_history(self):
        self.assertEqual(seasonal_naive_one([10, 20]), 15.0)
        self.assertEqual(seasonal_naive_one([]), 0.0)

    def test_seasonal_naive_forecast_recursion(self):
        history = [float(i) for i in range(1, 15)]  # 1..14
        self.assertEqual(seasonal_naive_forecast(history, 9),
                         [8.0, 9.0, 10.0, 11.0, 12.0, 13.0, 14.0, 8.0, 9.0])


class TestMetrics(unittest.TestCase):
    def test_wape_known_value(self):
        self.assertAlmostEqual(wape([10, 20], [12, 18]), 4 / 30)

    def test_wape_zero_actual(self):
        self.assertEqual(wape([0, 0], [1, 2]), 0.0)

    def test_wape_length_mismatch(self):
        with self.assertRaises(ValueError):
            wape([1], [1, 2])


class TestModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        data = generate(seed=42, days=200, sku_count=1)
        cls.dates, cls.qty, cls.promo = demand_series(data, "branch-a", "SKU-001")
        short = generate(seed=42, days=40, sku_count=1)
        cls.short_dates, cls.short_qty, cls.short_promo = demand_series(short, "branch-a", "SKU-001")

    def test_fit_and_forecast_with_engine_label(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FORECAST_ENGINE", None)
            model = DemandModel().fit(self.dates, self.qty, self.promo)
        # engine 必須明確標示實際路徑（numpy:ridge 或 fallback:*）
        self.assertTrue(
            model.engine.startswith("numpy:")
            or model.engine.startswith("sklearn:")
            or model.engine.startswith("baseline:")
            or model.engine.startswith("fallback:"),
            model.engine,
        )
        forecast = model.forecast(self.dates, self.qty, self.promo, horizon=14)
        self.assertEqual(len(forecast), 14)
        self.assertTrue(all(f["qty"] >= 0 for f in forecast))

    @unittest.skipUnless(HAS_NUMPY, "需要 numpy")
    def test_default_and_ridge_engine(self):
        for val in ("", "ridge", "  RIDGE  "):
            with self.subTest(val=val), patch.dict(os.environ, {"FORECAST_ENGINE": val}):
                model = DemandModel().fit(self.dates, self.qty, self.promo)
                self.assertEqual(model.engine, "numpy:ridge")

    @unittest.skipUnless(HAS_SKLEARN, "需要 sklearn 與 numpy")
    def test_hgb_engine_candidate(self):
        with patch.dict(os.environ, {"FORECAST_ENGINE": "hgb"}):
            model = DemandModel().fit(self.dates, self.qty, self.promo)
        self.assertEqual(model.engine, "sklearn:HistGradientBoostingRegressor(candidate)")

    @unittest.skipUnless(HAS_NUMPY, "需要 numpy")
    def test_hgb_unavailable_falls_back_to_ridge(self):
        with (
            patch.dict(os.environ, {"FORECAST_ENGINE": "hgb"}),
            patch.dict(sys.modules, {"sklearn": None, "sklearn.ensemble": None}),
        ):
            model = DemandModel().fit(self.dates, self.qty, self.promo)
        self.assertEqual(model.engine, "numpy:ridge(hgb-unavailable)")

    def test_ma_engine_without_numpy(self):
        with (
            patch.dict(os.environ, {"FORECAST_ENGINE": "ma"}),
            patch.dict(sys.modules, {"numpy": None}),
        ):
            model = DemandModel().fit(self.dates, self.qty, self.promo)
        self.assertEqual(model.engine, "baseline:seasonal-moving-average(configured)")
        fc = model.forecast(self.dates, self.qty, self.promo, horizon=7)
        self.assertEqual(len(fc), 7)

    @unittest.skipUnless(HAS_NUMPY, "需要 numpy")
    def test_unknown_engine_falls_back_to_ridge(self):
        with patch.dict(os.environ, {"FORECAST_ENGINE": "xgb"}):
            model = DemandModel().fit(self.dates, self.qty, self.promo)
        self.assertEqual(model.engine, "numpy:ridge(unknown-engine)")

    def test_no_numpy_falls_back_for_non_ma_settings(self):
        for cfg in ("", "ridge", "hgb", "xgb"):
            with (
                self.subTest(cfg=cfg),
                patch.dict(os.environ, {"FORECAST_ENGINE": cfg}),
                patch.dict(sys.modules, {"numpy": None}),
            ):
                model = DemandModel().fit(self.dates, self.qty, self.promo)
                self.assertEqual(model.engine, "fallback:seasonal-moving-average(no-numpy)")

    def test_insufficient_history_falls_back_regardless_of_setting(self):
        for cfg in ("", "ridge", "hgb", "ma", "xgb"):
            with self.subTest(cfg=cfg), patch.dict(os.environ, {"FORECAST_ENGINE": cfg}):
                model = DemandModel().fit(self.short_dates, self.short_qty, self.short_promo)
                self.assertEqual(
                    model.engine,
                    "fallback:seasonal-moving-average(insufficient-history)",
                )


class TestBacktestGate(unittest.TestCase):
    def test_gate_passes_when_both_horizons_beat_naive_and_ma(self):
        cands = {
            "naive": {"available": True, "wape_1d": 0.4000, "wape_7d": 0.4000},
            "ma": {"available": True, "wape_1d": 0.3000, "wape_7d": 0.3000},
            "ridge": {"available": True, "wape_1d": 0.2500, "wape_7d": 0.2600},
        }
        gate = backtest_script.evaluate_gate(cands, "ridge")
        self.assertTrue(gate["pass"])
        self.assertTrue(all(c["passed"] for c in gate["checks"]))

    def test_gate_fails_when_worse_than_ma_or_below_naive_threshold(self):
        # 情況 1：贏 naive ≥15%，但輸給移動平均（例如 HGB 或降級為 ma 本身）
        cands_lose_ma = {
            "naive": {"available": True, "wape_1d": 0.4000, "wape_7d": 0.4000},
            "ma": {"available": True, "wape_1d": 0.2800, "wape_7d": 0.2800},
            "hgb": {"available": True, "wape_1d": 0.3000, "wape_7d": 0.2900},
        }
        gate1 = backtest_script.evaluate_gate(cands_lose_ma, "hgb")
        self.assertFalse(gate1["pass"])
        failed_names = {c["name"] for c in gate1["checks"] if not c["passed"]}
        self.assertEqual(failed_names, {"1d_vs_ma", "7d_vs_ma"})

        # 情況 2：贏移動平均，但 7 天遞迴對 naive 改善未達 15%
        cands_low_imp = {
            "naive": {"available": True, "wape_1d": 0.4000, "wape_7d": 0.4000},
            "ma": {"available": True, "wape_1d": 0.3600, "wape_7d": 0.3600},
            "ridge": {"available": True, "wape_1d": 0.3200, "wape_7d": 0.3500},
        }
        gate2 = backtest_script.evaluate_gate(cands_low_imp, "ridge")
        self.assertFalse(gate2["pass"])
        failed2 = {c["name"] for c in gate2["checks"] if not c["passed"]}
        self.assertEqual(failed2, {"7d_vs_naive"})

    def test_small_synthetic_backtest_runs_fast_and_enforces_gate(self):
        # 小型合成資料（1 SKU × 3 據點、120 天、測試 14 天），執行時間 < 1 秒
        with patch.dict(os.environ, {"FORECAST_ENGINE": "ma"}):
            result = backtest_script.run_backtest(days=120, skus=1, test_days=14)
        self.assertEqual(result["params"]["series"], 3)
        self.assertEqual(result["service_candidate"], "ma")
        # 服務引擎為 ma 時，WAPE 不會低於 ma 本身，門檻必須 FAIL
        self.assertFalse(result["gate"]["pass"])


class TestRiskAndAnomaly(unittest.TestCase):
    def test_stockout_risk_high_when_cover_low(self):
        risk = stockout_risk(on_hand=5, forecast_7d=[20] * 7, history=[20] * 28)
        self.assertEqual(risk["risk_level"], "high")
        self.assertGreater(risk["stockout_probability"], 0.66)
        self.assertTrue(risk["drivers"])

    def test_stockout_risk_low_when_cover_high(self):
        risk = stockout_risk(on_hand=1000, forecast_7d=[10] * 7, history=[10] * 28)
        self.assertEqual(risk["risk_level"], "low")

    def test_zscore_detects_spike(self):
        values = [10.0] * 40 + [100.0]
        anomalies = zscore_anomalies(values)
        self.assertTrue(any(a["index"] == 40 for a in anomalies))

    def _make_dates(self, n: int, start: date = date(2025, 1, 1)) -> list[date]:
        return [start + timedelta(days=i) for i in range(n)]

    def test_residual_detects_spike(self):
        n = 60
        dates = self._make_dates(n)
        promo = [False] * n
        values = [20.0 if d.weekday() < 5 else 8.0 for d in dates]
        values[45] = 95.0
        anomalies = residual_anomalies(values, dates, promo)
        hit = [a for a in anomalies if a["index"] == 45]
        self.assertEqual(len(hit), 1)
        self.assertEqual(hit[0]["method"], "residual-mad")
        self.assertGreater(hit[0]["z"], 0)
        self.assertIn("expected", hit[0])

    def test_residual_does_not_flag_periodic_promo_peak(self):
        n = 120
        dates = self._make_dates(n)
        promo = [d.day in (1, 15) for d in dates]
        # 平日 20、週末 8，促銷日固定 1.8 倍（正常促銷高峰，不應誤報）
        values = []
        for d, is_p in zip(dates, promo):
            base = 20.0 if d.weekday() < 5 else 8.0
            values.append(base * 1.8 if is_p else base)
        anomalies = residual_anomalies(values, dates, promo)
        self.assertEqual(anomalies, [])

    def test_residual_short_history_returns_empty(self):
        dates = self._make_dates(15)
        promo = [False] * 15
        values = [10.0] * 14 + [200.0]
        self.assertEqual(residual_anomalies(values, dates, promo), [])

    def test_residual_all_zeros_safe_and_empty(self):
        n = 60
        dates = self._make_dates(n)
        promo = [d.day in (1, 15) for d in dates]
        values = [0.0] * n
        self.assertEqual(residual_anomalies(values, dates, promo), [])

    def test_residual_length_mismatch_raises(self):
        dates = self._make_dates(30)
        with self.assertRaises(ValueError):
            residual_anomalies([10.0] * 30, dates[:29], [False] * 30)
        with self.assertRaises(ValueError):
            residual_anomalies([10.0] * 30, dates, [False] * 28)

    def test_residual_is_strictly_causal(self):
        n = 90
        dates = self._make_dates(n)
        promo = [d.day in (1, 15) for d in dates]
        values_a = [20.0 if d.weekday() < 5 else 8.0 for d in dates]
        values_a[50] = 90.0  # 第 50 天設一個異常點
        values_b = list(values_a)
        # 劇烈改動第 50 天之後的資料，不得影響第 50 天及以前的判定
        for idx in range(51, n):
            values_b[idx] = 500.0 if idx % 2 == 0 else 0.0
        res_a = [a for a in residual_anomalies(values_a, dates, promo) if a["index"] <= 50]
        res_b = [a for a in residual_anomalies(values_b, dates, promo) if a["index"] <= 50]
        self.assertEqual(res_a, res_b)
        self.assertTrue(any(a["index"] == 50 for a in res_a))


if __name__ == "__main__":
    unittest.main()

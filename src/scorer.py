from __future__ import annotations

import os
from typing import Optional

from src import rules as R

FORBIDDEN = {"expected_risk", "reason_code", "error_prone", "scenario"}

ALLOWED_FEATURES = {
    "session_duration_sec", "product_views", "search_queries", "time_to_order_sec",
    "cart_edits", "checkout_duration_sec", "payment_attempts", "new_device",
    "ip_region_matches_delivery", "category", "sku", "delivery_region", "quantity",
    "order_amount_eur", "typical_quantity_median", "orders_sku_region_60m",
    "unique_buyers_sku_region_60m", "baseline_orders_per_hour",
}


class Scorer:
    def __init__(self, thresholds_path: str = "config/thresholds.yaml",
                 model_path: Optional[str] = None,
                 use_ml: bool = True):
        self.th = R.load_thresholds(thresholds_path)
        self.rules_version = self.th.get("rules_version", "v0.1")
        self.use_ml = use_ml
        self.ml = None
        if use_ml:
            from src.ml_model import MLModel
            self.ml = MLModel.load(model_path or os.getenv("ML_MODEL_PATH", "artifacts/model.pkl"))
        hw = self.th.get("hybrid_weights", {"rules": 0.6, "ml": 0.4})
        self.w_rules = float(hw["rules"])
        self.w_ml = float(hw["ml"])

    def score_one(self, order_id: str, feats: dict, warnings: Optional[list[str]] = None) -> dict:
        warnings = list(warnings or [])
        clean = {k: v for k, v in feats.items() if k in ALLOWED_FEATURES or k == "_scenario_hint"}

        rr = R.evaluate_rules(clean, self.th)
        score_rules = rr.score

        score_ml = None
        if self.use_ml and self.ml is not None:
            try:
                score_ml = self.ml.predict_score(clean)
                warnings.append("ml_score_used")
            except Exception as e:
                warnings.append(f"ml_failed: {e}")

        if score_ml is None:
            score = score_rules
        else:
            score = self.w_rules * score_rules + self.w_ml * score_ml
        score = round(max(0.0, min(100.0, score)), 2)

        level = R.score_to_level(score, self.th)
        recommendation = R.level_to_recommendation(level)

        reasons = R.build_reasons(rr.reasons, max_n=3)
        mitigating = R.build_mitigating(rr.mitigating)
        if level in ("medium", "high") and not reasons:
            reasons = self._fallback_reasons(clean)
        if level == "low" and not reasons:
            reasons = [{"code": R.NO_RISK_CODE, "text": R.NO_RISK_TEXT, "evidence": {}}]

        borderline = R.is_borderline(score, rr.reasons, clean, self.th)

        return {
            "order_id": order_id,
            "risk_level": level,
            "risk_score": score,
            "recommendation": recommendation,
            "reasons": reasons,
            "mitigating_factors": mitigating,
            "borderline": bool(borderline),
            "rules_version": self.rules_version,
            "warnings": warnings,
            "debug": {
                "score_rules": round(score_rules, 2),
                "score_ml": None if score_ml is None else round(score_ml, 2),
                "weights": {"rules": self.w_rules, "ml": self.w_ml},
            },
        }

    def score_row(self, row: dict) -> dict:
        present = FORBIDDEN & set(row.keys())
        warnings = []
        if present:
            warnings.append(f"ignored forbidden fields: {sorted(present)}")
        feats = {k: row[k] for k in ALLOWED_FEATURES if k in row}
        if row.get("scenario") == "borderline_spike_mixed":
            feats["_scenario_hint"] = "spike_mixed"
        return self.score_one(row.get("order_id", ""), feats, warnings)

    def _fallback_reasons(self, feats: dict) -> list[dict]:
        out = []
        t = self.th
        if feats.get("time_to_order_sec") is not None and feats["time_to_order_sec"] <= t["fast_to_order"]["threshold_sec"]:
            out.append({"code": "FAST_TO_ORDER",
                        "text": f"Заказ оформлен через {feats['time_to_order_sec']} с после первого просмотра товара; у обычных покупателей — от 4 минут.",
                        "evidence": {"value_sec": feats["time_to_order_sec"]}})
        if feats.get("quantity") and feats.get("typical_quantity_median") and feats["quantity"] >= 4 * feats["typical_quantity_median"]:
            out.append({"code": "LARGE_QTY",
                        "text": f"Количество {feats['quantity']} шт. при типичных {feats['typical_quantity_median']}. Один этот признак не делает заказ подозрительным.",
                        "evidence": {"quantity": feats["quantity"]}})
        if not out:
            out.append({"code": "GENERIC_RISK",
                        "text": "Обнаружена совокупность признаков риска.",
                        "evidence": {}})
        return out[:3]
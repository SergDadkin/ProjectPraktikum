from __future__ import annotations

import importlib
import logging
from typing import Any

logger = logging.getLogger(__name__)

LEVEL_TO_REC = {"low": "PASS", "medium": "REVIEW", "high": "HOLD"}
FAST_SIGNALS = {"FAST_TO_ORDER", "FAST_CHECKOUT", "SHALLOW_BROWSING"}
STRONG_SIGNALS = {
    "LARGE_QTY",
    "REPEATED_PAYMENT",
    "DEVICE_REGION_MISMATCH",
    "LOW_BUYER_DIVERSITY",
}
REASON_PRIORITY = [
    "FAST_TO_ORDER",
    "LOW_BUYER_DIVERSITY",
    "LARGE_QTY",
    "FAST_CHECKOUT",
    "REPEATED_PAYMENT",
    "SHALLOW_BROWSING",
    "DEVICE_REGION_MISMATCH",
]


class FallbackScorer:
    rules_version = "fallback-v0.1"

    def evaluate(self, p: dict[str, Any]) -> dict[str, Any]:
        signals: dict[str, Any] = {}

        if float(p["time_to_order_sec"]) <= 90:
            signals["FAST_TO_ORDER"] = float(p["time_to_order_sec"])
        if float(p["checkout_duration_sec"]) <= 35:
            signals["FAST_CHECKOUT"] = float(p["checkout_duration_sec"])
        if int(p["product_views"]) <= 2 and int(p["search_queries"]) <= 1:
            signals["SHALLOW_BROWSING"] = int(p["product_views"])
        if int(p["payment_attempts"]) >= 2:
            signals["REPEATED_PAYMENT"] = int(p["payment_attempts"])
        if bool(p["new_device"]) and not bool(p["ip_region_matches_delivery"]):
            signals["DEVICE_REGION_MISMATCH"] = True
        if float(p["quantity"]) >= 4.0 * float(p["typical_quantity_median"]):
            signals["LARGE_QTY"] = int(p["quantity"])

        orders = int(p["orders_sku_region_60m"])
        buyers = int(p["unique_buyers_sku_region_60m"])
        diversity = (buyers / orders) if orders else 1.0
        if orders >= 8 and diversity < 0.7:
            signals["LOW_BUYER_DIVERSITY"] = (orders, buyers)

        baseline = float(p["baseline_orders_per_hour"])
        honest_spike = (
            baseline > 0
            and orders >= 5.0 * baseline
            and diversity >= 0.8
        )

        present = set(signals)
        fast = bool(present & FAST_SIGNALS)
        strong_present = present & STRONG_SIGNALS

        if honest_spike and not (fast and (strong_present - {"LARGE_QTY"})):
            level = "low"
        elif "LOW_BUYER_DIVERSITY" in present and fast:
            level = "high"
        elif "LARGE_QTY" in present and fast and (
            present & {"REPEATED_PAYMENT", "LOW_BUYER_DIVERSITY", "DEVICE_REGION_MISMATCH"}
        ):
            level = "high"
        elif fast:
            level = "medium"
        elif (strong_present - {"LARGE_QTY"}):
            level = "medium"
        else:
            level = "low"

        reasons: list[dict[str, Any]] = []
        for code in REASON_PRIORITY:
            if code in signals:
                reasons.append(self._make_reason(code, p, signals[code]))
        reasons = reasons[:3]

        if level == "low" and not reasons:
            reasons = [{"code": "NO_RISK_SIGNALS", "text": "Признаков риска не найдено.", "evidence": {}}]
        elif level == "low" and honest_spike:
            reasons = [{"code": "NO_RISK_SIGNALS", "text": "Признаков риска не найдено.", "evidence": {}}]

        mitigating: list[dict[str, Any]] = []
        if honest_spike:
            ratio = orders / baseline if baseline else 0.0
            mitigating.append({
                "code": "HONEST_SPIKE_PATTERN",
                "text": f"Заказов много (в {ratio:.1f} раз больше обычного), но покупатели разные: похоже на настоящий всплеск спроса.",
                "evidence": {"orders_60m": orders, "baseline": baseline, "buyer_diversity": round(diversity, 2)},
            })

        score = {"low": 0.15, "medium": 0.55, "high": 0.85}[level]
        score = min(0.99, score + 0.01 * len(signals))
        if honest_spike:
            score = max(0.05, score - 0.1)

        borderline = level == "medium" or (level == "high" and len(signals) <= 2)

        return {
            "order_id": p["order_id"],
            "risk_level": level,
            "risk_score": round(score, 3),
            "recommendation": LEVEL_TO_REC[level],
            "reasons": reasons,
            "mitigating_factors": mitigating,
            "borderline": borderline,
            "rules_version": self.rules_version,
        }

    def _make_reason(self, code: str, p: dict[str, Any], value: Any) -> dict[str, Any]:
        qty = int(p["quantity"])
        typ = float(p["typical_quantity_median"])
        if code == "FAST_TO_ORDER":
            return {"code": code, "text": f"Заказ оформлен через {int(value)} с после первого просмотра товара; у обычных покупателей — от 4 минут.", "evidence": {}}
        if code == "FAST_CHECKOUT":
            return {"code": code, "text": f"Оформление заняло {int(value)} с; обычно — от 1 минуты.", "evidence": {}}
        if code == "SHALLOW_BROWSING":
            return {"code": code, "text": f"Просмотрено только {int(value)} карточек товара, поиска почти не было, но заказ оформлен сразу.", "evidence": {}}
        if code == "REPEATED_PAYMENT":
            return {"code": code, "text": f"Оплата выполнялась {int(value)} раза; у обычных заказов — одна попытка.", "evidence": {}}
        if code == "DEVICE_REGION_MISMATCH":
            return {"code": code, "text": "Новое устройство, регион подключения не совпадает с регионом доставки.", "evidence": {}}
        if code == "LARGE_QTY":
            return {"code": code, "text": f"Количество {qty} шт. при типичных {typ:.0f}. Один этот признак не делает заказ подозрительным.", "evidence": {}}
        if code == "LOW_BUYER_DIVERSITY":
            orders, buyers = value
            return {"code": code, "text": f"За последний час {orders} заказов этого товара в регионе сделали {buyers} разных покупателей.", "evidence": {}}
        return {"code": code, "text": code, "evidence": {}}


def build_scorer() -> Any:
    """Пытается импортировать реальный Scorer Матвея."""
    try:
        module = importlib.import_module("src.scorer")
        cls = getattr(module, "Scorer", None)
        if cls:
            try:
                # Пытаемся передать пути к файлам из структуры Матвея
                instance = cls(thresholds_path="config/thresholds.yaml", model_path="artifacts/model.pkl")
                logger.info("Loaded Matvey's Scorer with paths.")
                return instance
            except Exception as e:
                logger.warning(f"Init Scorer with paths failed: {e}. Trying without args...")
                try:
                    instance = cls()
                    logger.info("Loaded Matvey's Scorer without args.")
                    return instance
                except Exception as e2:
                    logger.error(f"Init Scorer completely failed: {e2}")
    except Exception as exc:
        logger.warning("Cannot import src.scorer: %s", exc)
    logger.warning("Using FallbackScorer")
    return FallbackScorer()


def call_scorer(scorer: Any, payload: dict[str, Any]) -> Any:
    """Поддерживает score_row, score_one Матвея и evaluate (fallback)."""
    for method in ("evaluate", "score_row", "score_one", "score", "predict"):
        fn = getattr(scorer, method, None)
        if callable(fn):
            if method in ("score_row", "score_one"):
                # Матвей ждет (order_id, feats, warnings)
                return fn(payload.get("order_id", ""), payload, [])
            return fn(payload)
    if callable(scorer):
        return scorer(payload)
    raise TypeError("Scorer object has no callable interface")


def get_rules_version(scorer: Any) -> str:
    for attr in ("rules_version", "RULES_VERSION", "version"):
        value = getattr(scorer, attr, None)
        if isinstance(value, str) and value:
            return value
    return "v0.1"


def normalize_result(raw: Any, payload: dict[str, Any], rules_version: str) -> dict[str, Any]:
    if hasattr(raw, "model_dump"):
        data = raw.model_dump()
    elif hasattr(raw, "dict") and not isinstance(raw, dict):
        try: data = raw.dict()
        except Exception: data = {}
    elif isinstance(raw, dict):
        data = dict(raw)
    else:
        data = {key: getattr(raw, key) for key in ("risk_level", "risk_score", "recommendation", "reasons", "mitigating_factors", "borderline") if hasattr(raw, key)}

    level = str(data.get("risk_level", "")).lower()
    if level not in LEVEL_TO_REC:
        try: score = float(data.get("risk_score", 0) or 0)
        except: score = 0.0
        if score >= 0.66: level = "high"
        elif score >= 0.33: level = "medium"
        else: level = "low"

    recommendation = str(data.get("recommendation") or LEVEL_TO_REC[level]).upper()
    if recommendation not in ("PASS", "REVIEW", "HOLD"):
        recommendation = LEVEL_TO_REC[level]

    reasons_in = data.get("reasons") or []
    reasons: list[dict[str, Any]] = []
    if isinstance(reasons_in, list):
        for r in reasons_in[:3]:
            if isinstance(r, dict):
                reasons.append({"code": str(r.get("code", "")), "text": str(r.get("text", "")), "evidence": r.get("evidence") or {}})

    if level in ("medium", "high") and not reasons:
        reasons = [{"code": "NO_DETAILS", "text": "Причина не указана оценщиком.", "evidence": {}}]

    mitigating = data.get("mitigating_factors") or []
    if not isinstance(mitigating, list): mitigating = [mitigating]

    try: score = float(data.get("risk_score") or {"low": 0.15, "medium": 0.55, "high": 0.85}[level])
    except: score = {"low": 0.15, "medium": 0.55, "high": 0.85}[level]

    return {
        "order_id": str(data.get("order_id") or payload.get("order_id", "")),
        "risk_level": level,
        "risk_score": round(score, 3),
        "recommendation": recommendation,
        "reasons": reasons,
        "mitigating_factors": mitigating,
        "borderline": bool(data.get("borderline", level == "medium")),
        "rules_version": str(data.get("rules_version") or rules_version),
    }
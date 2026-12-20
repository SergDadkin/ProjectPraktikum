from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import yaml


@dataclass
class Reason:
    code: str
    text: str
    evidence: dict[str, Any]
    weight: float = 0.0


@dataclass
class RuleResult:
    reasons: list[Reason] = field(default_factory=list)
    mitigating: list[Reason] = field(default_factory=list)
    score: float = 0.0
    triggered: dict[str, bool] = field(default_factory=dict)


def load_thresholds(path: str = "config/thresholds.yaml") -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _ratio_unique(orders_60m, unique_buyers):
    if orders_60m in (None, 0) or unique_buyers is None:
        return None
    return unique_buyers / orders_60m


def _fmt_sec(sec: int) -> str:
    return f"{sec} с"


def evaluate_rules(feats: dict, th: dict) -> RuleResult:
    res = RuleResult()
    t = th

    tto = feats.get("time_to_order_sec")
    if tto is not None and tto <= t["fast_to_order"]["threshold_sec"]:
        res.reasons.append(Reason(
            code="FAST_TO_ORDER",
            text=(f"Заказ оформлен через {_fmt_sec(tto)} после первого просмотра товара; "
                  f"у обычных покупателей — от {t['fast_to_order']['normal_reference_min']} минут."),
            evidence={"value_sec": tto, "normal_min_sec": t["fast_to_order"]["normal_reference_min"] * 60},
            weight=25,
        ))
        res.triggered["FAST_TO_ORDER"] = True

    cod = feats.get("checkout_duration_sec")
    if cod is not None and cod <= t["fast_checkout"]["threshold_sec"]:
        res.reasons.append(Reason(
            code="FAST_CHECKOUT",
            text=(f"Оформление заняло {_fmt_sec(cod)}; обычно — от "
                  f"{t['fast_checkout']['normal_reference_min']} минуты."),
            evidence={"value_sec": cod, "normal_min_sec": t["fast_checkout"]["normal_reference_min"] * 60},
            weight=20,
        ))
        res.triggered["FAST_CHECKOUT"] = True

    pv = feats.get("product_views")
    sq = feats.get("search_queries")
    if (pv is not None and sq is not None
            and pv <= t["shallow_browsing"]["max_product_views"]
            and sq <= t["shallow_browsing"]["max_search_queries"]):
        res.reasons.append(Reason(
            code="SHALLOW_BROWSING",
            text=(f"Просмотрено только {pv} карточек товара, поиска почти не было, "
                  f"но заказ оформлен сразу."),
            evidence={"product_views": pv, "search_queries": sq,
                      "max_views": t["shallow_browsing"]["max_product_views"]},
            weight=15,
        ))
        res.triggered["SHALLOW_BROWSING"] = True

    pa = feats.get("payment_attempts")
    if pa is not None and pa >= t["repeated_payment"]["min_attempts"]:
        res.reasons.append(Reason(
            code="REPEATED_PAYMENT",
            text=f"Оплата выполнялась {pa} раза; у обычных заказов — одна попытка.",
            evidence={"payment_attempts": pa, "normal_attempts": 1},
            weight=15,
        ))
        res.triggered["REPEATED_PAYMENT"] = True

    nd = feats.get("new_device")
    ipm = feats.get("ip_region_matches_delivery")
    if nd == 1 and ipm == 0:
        res.reasons.append(Reason(
            code="DEVICE_REGION_MISMATCH",
            text="Новое устройство, регион подключения не совпадает с регионом доставки.",
            evidence={"new_device": nd, "ip_region_matches_delivery": ipm},
            weight=15,
        ))
        res.triggered["DEVICE_REGION_MISMATCH"] = True

    q = feats.get("quantity")
    tq = feats.get("typical_quantity_median")
    if q is not None and tq and q >= t["large_qty"]["multiplier"] * tq:
        res.reasons.append(Reason(
            code="LARGE_QTY",
            text=(f"Количество {q} шт. при типичных {tq}. Один этот признак "
                  f"не делает заказ подозрительным."),
            evidence={"quantity": q, "typical_median": tq,
                      "multiplier": t["large_qty"]["multiplier"]},
            weight=10,
        ))
        res.triggered["LARGE_QTY"] = True

    o60 = feats.get("orders_sku_region_60m")
    ub = feats.get("unique_buyers_sku_region_60m")
    ratio = _ratio_unique(o60, ub)
    if (o60 is not None and ratio is not None
            and o60 >= t["low_buyer_diversity"]["min_orders_60m"]
            and ratio < t["low_buyer_diversity"]["max_unique_ratio"]):
        res.reasons.append(Reason(
            code="LOW_BUYER_DIVERSITY",
            text=(f"За последний час {o60} заказов этого товара в регионе "
                  f"сделали {ub} разных покупателей."),
            evidence={"orders_60m": o60, "unique_buyers": ub, "unique_ratio": round(ratio, 3),
                      "min_orders": t["low_buyer_diversity"]["min_orders_60m"]},
            weight=30,
        ))
        res.triggered["LOW_BUYER_DIVERSITY"] = True

    baseline = feats.get("baseline_orders_per_hour")
    if (o60 is not None and baseline and ratio is not None
            and o60 >= t["honest_spike"]["min_orders_multiplier"] * baseline
            and ratio >= t["honest_spike"]["min_unique_ratio"]):
        k = round(o60 / baseline, 1)
        res.mitigating.append(Reason(
            code="HONEST_SPIKE_PATTERN",
            text=(f"Заказов много (в {k} раз больше обычного), но покупатели разные: "
                  f"похоже на настоящий всплеск спроса."),
            evidence={"orders_60m": o60, "unique_ratio": round(ratio, 3),
                      "baseline": baseline, "times_over_baseline": k},
            weight=-40,
        ))
        res.triggered["HONEST_SPIKE_PATTERN"] = True

    score = 0.0
    for r in res.reasons:
        score += r.weight
    for m in res.mitigating:
        score += m.weight
    if len(res.reasons) == 1 and res.reasons[0].code == "LARGE_QTY":
        score = min(score, th["score_thresholds"]["medium_max"])
    res.score = max(0.0, min(100.0, score))
    return res


def score_to_level(score: float, th: dict) -> str:
    st = th["score_thresholds"]
    if score <= st["low_max"]:
        return "low"
    if score <= st["medium_max"]:
        return "medium"
    return "high"


def level_to_recommendation(level: str) -> str:
    return {"low": "PASS", "medium": "REVIEW", "high": "HOLD"}[level]


def is_borderline(score: float, reasons: list[Reason], feats: dict, th: dict) -> bool:
    st = th["score_thresholds"]
    margin = th["borderline"]["score_margin"]
    for edge in (st["low_max"], st["medium_max"]):
        if abs(score - edge) <= margin:
            return True
    if feats.get("_scenario_hint") == "spike_mixed" and len(reasons) <= 2:
        return True
    return False


def build_reasons(reasons: list[Reason], max_n: int = 3) -> list[dict]:
    top = sorted(reasons, key=lambda r: abs(r.weight), reverse=True)[:max_n]
    return [{"code": r.code, "text": r.text, "evidence": r.evidence} for r in top]


def build_mitigating(mitigating: list[Reason]) -> list[dict]:
    return [{"code": m.code, "text": m.text, "evidence": m.evidence} for m in mitigating]


NO_RISK_TEXT = "Признаков риска не найдено."
NO_RISK_CODE = "NO_RISK_SIGNALS"
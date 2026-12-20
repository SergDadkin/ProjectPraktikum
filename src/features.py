
from __future__ import annotations

import numpy as np
import pandas as pd

NUMERIC_FEATURES = [
    "session_duration_sec", "product_views", "search_queries", "time_to_order_sec",
    "cart_edits", "checkout_duration_sec", "payment_attempts", "new_device",
    "ip_region_matches_delivery", "quantity", "order_amount_eur",
    "typical_quantity_median", "orders_sku_region_60m",
    "unique_buyers_sku_region_60m", "baseline_orders_per_hour",
]

CATEGORICAL_FEATURES = ["category", "delivery_region"]

FORBIDDEN = {"expected_risk", "reason_code", "error_prone", "scenario"}


def _safe_div(a, b):
    return np.where((b is None) | (b == 0), 0.0, a / b)


def build_features(df: pd.DataFrame, include_category: bool = True) -> pd.DataFrame:
    df = df.drop(columns=[c for c in FORBIDDEN if c in df.columns], errors="ignore")
    X = pd.DataFrame(index=df.index)

    for col in NUMERIC_FEATURES:
        if col in df.columns:
            X[col] = pd.to_numeric(df[col], errors="coerce").fillna(0)
        else:
            X[col] = 0

    X["qty_ratio"] = _safe_div(X["quantity"], X["typical_quantity_median"].replace(0, np.nan))
    X["qty_ratio"] = X["qty_ratio"].fillna(0)
    X["buyer_diversity_ratio"] = _safe_div(
        X["unique_buyers_sku_region_60m"], X["orders_sku_region_60m"].replace(0, np.nan)
    )
    X["buyer_diversity_ratio"] = X["buyer_diversity_ratio"].fillna(1.0)
    X["orders_vs_baseline"] = _safe_div(
        X["orders_sku_region_60m"], X["baseline_orders_per_hour"].replace(0, np.nan)
    )
    X["orders_vs_baseline"] = X["orders_vs_baseline"].fillna(1.0)
    X["checkout_per_view"] = _safe_div(
        X["checkout_duration_sec"], X["product_views"].replace(0, np.nan)
    )
    X["checkout_per_view"] = X["checkout_per_view"].fillna(0)
    X["fast_session_flag"] = ((X["time_to_order_sec"] <= 90) & (X["checkout_duration_sec"] <= 35)).astype(int)
    X["mismatch_flag"] = ((X["new_device"] == 1) & (X["ip_region_matches_delivery"] == 0)).astype(int)

    if include_category:
        for col in CATEGORICAL_FEATURES:
            if col in df.columns:
                dummies = pd.get_dummies(df[col].astype(str), prefix=col, drop_first=True)
                X = pd.concat([X, dummies], axis=1)

    return X


def get_feature_names(include_category: bool = True) -> list[str]:
    base = NUMERIC_FEATURES + [
        "qty_ratio", "buyer_diversity_ratio", "orders_vs_baseline",
        "checkout_per_view", "fast_session_flag", "mismatch_flag",
    ]
    if include_category:
        base += [f"{c}_*" for c in CATEGORICAL_FEATURES]
    return base
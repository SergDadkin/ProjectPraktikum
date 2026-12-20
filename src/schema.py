from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field, model_validator

FORBIDDEN_FIELDS = {"expected_risk", "reason_code", "error_prone", "scenario"}
SERVICE_FIELDS = {"order_id", "session_id", "created_at", "split", "episode_id"}


class OrderFeatures(BaseModel):
    session_duration_sec: Optional[int] = Field(None, ge=0)
    product_views: Optional[int] = Field(None, ge=0)
    search_queries: Optional[int] = Field(None, ge=0)
    time_to_order_sec: Optional[int] = Field(None, ge=0)
    cart_edits: Optional[int] = Field(None, ge=0)
    checkout_duration_sec: Optional[int] = Field(None, ge=0)
    payment_attempts: Optional[int] = Field(None, ge=0)
    new_device: Optional[int] = Field(None, ge=0, le=1)
    ip_region_matches_delivery: Optional[int] = Field(None, ge=0, le=1)
    category: Optional[str] = None
    sku: Optional[str] = None
    delivery_region: Optional[str] = None
    quantity: Optional[int] = Field(None, ge=0)
    order_amount_eur: Optional[float] = Field(None, ge=0)
    typical_quantity_median: Optional[int] = Field(None, ge=0)
    orders_sku_region_60m: Optional[int] = Field(None, ge=0)
    unique_buyers_sku_region_60m: Optional[int] = Field(None, ge=0)
    baseline_orders_per_hour: Optional[float] = Field(None, ge=0)

    @model_validator(mode="before")
    @classmethod
    def reject_or_drop_forbidden(cls, values):
        if not isinstance(values, dict):
            return values
        present = FORBIDDEN_FIELDS & set(values.keys())
        if present:
            values = {k: v for k, v in values.items() if k not in FORBIDDEN_FIELDS}
            values["_warnings"] = [f"ignored forbidden fields: {sorted(present)}"]
        return values


class ScoreRequest(BaseModel):
    order_id: str
    features: OrderFeatures
    session_id: Optional[str] = None
    created_at: Optional[str] = None


class ScoreResponse(BaseModel):
    order_id: str
    risk_level: str
    risk_score: float
    recommendation: str
    reasons: list[dict]
    mitigating_factors: list[dict]
    borderline: bool
    rules_version: str
    warnings: list[str] = []


def validate_dataset_columns(columns: list[str]) -> list[str]:
    return [c for c in columns if c in FORBIDDEN_FIELDS]
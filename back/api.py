from __future__ import annotations

import io
import json
import os
import threading
from collections import Counter, defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal, Optional

import pandas as pd
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.scorer_adapter import (
    build_scorer,
    call_scorer,
    get_rules_version,
    normalize_result,
)

BASE_DIR = Path(__file__).resolve().parent.parent
AUDIT_LOG_PATH = Path(
    os.getenv("AUDIT_LOG_PATH", str(BASE_DIR / "logs" / "audit_log.jsonl"))
)
if not AUDIT_LOG_PATH.is_absolute():
    AUDIT_LOG_PATH = (BASE_DIR / AUDIT_LOG_PATH).resolve()

AUDIT_LOCK = threading.Lock()
SCORER: Any = None

class EvaluateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    order_id: str = Field(..., min_length=1, max_length=128)
    session_id: Optional[str] = Field(None, max_length=128)
    created_at: Optional[datetime] = None
    split: Optional[Literal["tune", "holdout"]] = None

    session_duration_sec: float = Field(..., ge=0)
    product_views: int = Field(..., ge=0)
    search_queries: int = Field(..., ge=0)
    time_to_order_sec: float = Field(..., ge=0)
    cart_edits: int = Field(..., ge=0)
    checkout_duration_sec: float = Field(..., ge=0)
    payment_attempts: int = Field(..., ge=0)
    new_device: bool
    ip_region_matches_delivery: bool

    category: str = Field(..., min_length=1, max_length=128)
    sku: str = Field(..., min_length=1, max_length=128)
    delivery_region: str = Field(..., min_length=1, max_length=128)
    quantity: int = Field(..., ge=1)
    order_amount_eur: float = Field(..., ge=0)
    typical_quantity_median: float = Field(..., gt=0)

    orders_sku_region_60m: int = Field(..., ge=0)
    unique_buyers_sku_region_60m: int = Field(..., ge=0)
    baseline_orders_per_hour: float = Field(..., gt=0)
    pickup_point_id: Optional[str] = Field(None, description="Выбранный ПВЗ")

class Reason(BaseModel):
    code: str
    text: str
    evidence: dict[str, Any] = Field(default_factory=dict)

class EvaluateResponse(BaseModel):
    order_id: str
    risk_level: Literal["low", "medium", "high"]
    risk_score: float
    recommendation: Literal["PASS", "REVIEW", "HOLD"]
    reasons: list[Reason]
    mitigating_factors: list[Any] = Field(default_factory=list)
    borderline: bool
    rules_version: str

class OperatorDecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    order_id: str = Field(..., min_length=1, max_length=128)
    decision: Literal["CONFIRM", "REQUEST_INFO", "REJECT", "ESCALATE"]
    comment: Optional[str] = Field(None, max_length=2000)
    evaluation: Optional[dict[str, Any]] = None

    @model_validator(mode="after")
    def validate_reject_comment(self) -> "OperatorDecisionRequest":
        if self.decision == "REJECT" and not (self.comment or "").strip():
            raise ValueError("Для решения REJECT необходимо указать причину в поле comment")
        return self

# ОБНОВЛЕНО: Добавлены действия "CHANGE_ADDRESS" (смена адреса) и "PREPAY" (предоплата)
class BuyerActionRequest(BaseModel):
    order_id: str
    action: Literal["CONFIRM_ORDER", "CHANGE_ADDRESS", "PREPAY", "CANCEL_ORDER"]
    new_address: Optional[str] = None
    evaluation: dict[str, Any]

@asynccontextmanager
async def lifespan(app: FastAPI):
    global SCORER
    SCORER = build_scorer()
    AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    yield

app = FastAPI(title="Antifraud API (Stage 3)", version="2.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "rules_version": get_rules_version(SCORER)}

@app.post("/api/v1/evaluate", response_model=EvaluateResponse)
def evaluate(request: EvaluateRequest) -> EvaluateResponse:
    payload = request.model_dump()
    try:
        raw = call_scorer(SCORER, payload)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Scorer failure: {exc}")
    result = normalize_result(raw, payload, get_rules_version(SCORER))
    return EvaluateResponse(**result)

@app.post("/api/v1/buyer/action")
def buyer_action(request: BuyerActionRequest) -> dict[str, Any]:
    record = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "actor": "BUYER",
        "order_id": request.order_id,
        "action": request.action,
        "new_address": request.new_address,
        "system_verdict": request.evaluation,
    }
    try:
        line = json.dumps(record, ensure_ascii=False)
        with AUDIT_LOCK:
            with AUDIT_LOG_PATH.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Cannot write audit log: {exc}")
    return {"status": "saved", "record": record}

@app.post("/api/v1/operator/decision")
def operator_decision(request: OperatorDecisionRequest) -> dict[str, Any]:
    record = {
        "created_at": datetime.now(timezone.utc).isoformat(),
        "actor": "OPERATOR",
        "order_id": request.order_id,
        "decision": request.decision,
        "comment": request.comment,
        "evaluation": request.evaluation,
    }
    try:
        line = json.dumps(record, ensure_ascii=False)
        with AUDIT_LOCK:
            with AUDIT_LOG_PATH.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Cannot write audit log: {exc}")
    return {"status": "saved", "record": record}

@app.get("/api/v1/operator/decisions")
def list_decisions(limit: int = 500) -> dict[str, Any]:
    if not AUDIT_LOG_PATH.exists():
        return {"total": 0, "items": []}
    items: list[dict[str, Any]] = []
    try:
        with AUDIT_LOG_PATH.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    items.append(json.loads(line))
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Cannot read audit log: {exc}")
    items = items[-limit:]
    items.reverse()
    return {"total": len(items), "items": items}

@app.post("/api/v1/batch")
async def batch_evaluate(file: UploadFile = File(...)) -> dict[str, Any]:
    raw_bytes = await file.read()
    try:
        df = pd.read_csv(io.BytesIO(raw_bytes))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Cannot parse CSV: {exc}")

    allowed = set(EvaluateRequest.model_fields.keys())
    records: list[dict[str, Any]] = []
    errors = 0

    for _, row in df.iterrows():
        payload = {k: row[k] for k in allowed if k in df.columns and pd.notna(row[k])}
        try:
            req = EvaluateRequest(**payload)
        except Exception:
            errors += 1
            continue
        dumped = req.model_dump()
        try:
            raw = call_scorer(SCORER, dumped)
            result = normalize_result(raw, dumped, get_rules_version(SCORER))
        except Exception:
            errors += 1
            continue
        result["category"] = req.category
        result["delivery_region"] = req.delivery_region
        result["quantity"] = req.quantity
        result["created_at"] = (req.created_at.isoformat() if req.created_at else "")
        records.append(result)

    level_counter = Counter(r["risk_level"] for r in records)
    rec_counter = Counter(r["recommendation"] for r in records)
    
    groups = defaultdict(lambda: {"count": 0, "high": 0, "medium": 0, "low": 0})
    for r in records:
        hour = (r.get("created_at") or "")[:13]
        key = (r["category"], r["delivery_region"], hour)
        groups[key]["count"] += 1
        groups[key][r["risk_level"]] += 1

    grouped_spikes = [{"category": k[0], "delivery_region": k[1], "hour": k[2], **v} for k, v in groups.items() if v["count"] >= 3]
    grouped_spikes.sort(key=lambda x: x["count"], reverse=True)

    return {
        "total": len(records),
        "errors": errors,
        "level_distribution": dict(level_counter),
        "recommendation_distribution": dict(rec_counter),
        "borderline": sum(1 for r in records if r["borderline"]),
        "top_reasons": [{"code": c, "count": n} for c, n in Counter(rs["code"] for r in records for rs in r["reasons"] if rs["code"] != "NO_RISK_SIGNALS").most_common(10)],
        "grouped_spikes": grouped_spikes[:20],
        "results": records[:1500],
    }
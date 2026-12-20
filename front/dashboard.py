from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from uuid import uuid4

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000").rstrip("/")
BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / "data"

st.set_page_config(page_title="Ozon Antifraud Console", page_icon="🛡️", layout="wide")

st.markdown(
    """
    <style>
      .verdict-card { padding: 22px; border-radius: 16px; color: #fff; margin-bottom: 16px; }
      .verdict-low { background: linear-gradient(135deg, #16a34a, #22c55e); }
      .verdict-medium { background: linear-gradient(135deg, #d97706, #f59e0b); }
      .verdict-high { background: linear-gradient(135deg, #dc2626, #ef4444); }
      .verdict-title { font-size: 24px; font-weight: 700; margin: 0; }
      .verdict-sub { font-size: 14px; opacity: .92; margin-top: 6px; }
      .reason-item { background: #f9fafb; border-left: 4px solid #6366f1; padding: 10px 14px; border-radius: 8px; margin-bottom: 8px; color: #1f2937; }
      .reason-code { font-family: monospace; font-size: 11px; color: #4f46e5; margin-bottom: 4px; }
    </style>
    """, unsafe_allow_html=True
)

def api_get(path: str):
    try: return requests.get(f"{BACKEND_URL}{path}", timeout=10.0)
    except requests.RequestException as exc: return exc

def api_post_json(path: str, payload: dict):
    try: return requests.post(f"{BACKEND_URL}{path}", json=payload, timeout=15.0)
    except requests.RequestException as exc: return exc

def api_post_file(path: str, filename: str, content: bytes):
    try:
        return requests.post(f"{BACKEND_URL}{path}", files={"file": (filename, content, "text/csv")}, timeout=60.0)
    except requests.RequestException as exc: return exc

def ensure_state(key: str, default):
    if key not in st.session_state: st.session_state[key] = default

def state_key(field: str) -> str: return f"field_{field}"

PRESETS = {
    "🟢 Обычная покупка (S1)": {
        "category": "tires", "sku": "TIRE-MICHELIN", "delivery_region": "moscow", "quantity": 2, "order_amount_eur": 180.0, "typical_quantity_median": 4.0,
        "session_duration_sec": 720.0, "product_views": 7, "search_queries": 3, "time_to_order_sec": 420.0, "cart_edits": 1, "checkout_duration_sec": 150.0,
        "payment_attempts": 1, "new_device": False, "ip_region_matches_delivery": True, "orders_sku_region_60m": 3, "unique_buyers_sku_region_60m": 3, "baseline_orders_per_hour": 4.5
    },
    "🟢 Крупный B2B (S2)": {
        "category": "tires", "sku": "TIRE-NOKIAN", "delivery_region": "spb", "quantity": 26, "order_amount_eur": 2340.0, "typical_quantity_median": 2.0,
        "session_duration_sec": 960.0, "product_views": 9, "search_queries": 4, "time_to_order_sec": 936.0, "cart_edits": 2, "checkout_duration_sec": 240.0,
        "payment_attempts": 1, "new_device": False, "ip_region_matches_delivery": True, "orders_sku_region_60m": 2, "unique_buyers_sku_region_60m": 2, "baseline_orders_per_hour": 4.5
    },
    "🔴 Бот-атака: 150 шин (S3)": {
        "category": "tires", "sku": "TIRE-BULK", "delivery_region": "moscow", "quantity": 150, "order_amount_eur": 13500.0, "typical_quantity_median": 4.0,
        "session_duration_sec": 55.0, "product_views": 1, "search_queries": 0, "time_to_order_sec": 39.0, "cart_edits": 0, "checkout_duration_sec": 20.0,
        "payment_attempts": 3, "new_device": True, "ip_region_matches_delivery": False, "orders_sku_region_60m": 12, "unique_buyers_sku_region_60m": 2, "baseline_orders_per_hour": 4.5
    },
    "🟢 Честный всплеск (S4)": {
        "category": "tires", "sku": "TIRE-SPIKE", "delivery_region": "kazan", "quantity": 8, "order_amount_eur": 720.0, "typical_quantity_median": 4.0,
        "session_duration_sec": 480.0, "product_views": 6, "search_queries": 2, "time_to_order_sec": 300.0, "cart_edits": 1, "checkout_duration_sec": 120.0,
        "payment_attempts": 1, "new_device": False, "ip_region_matches_delivery": True, "orders_sku_region_60m": 34, "unique_buyers_sku_region_60m": 31, "baseline_orders_per_hour": 4.5
    },
    "🟡 Спорный (S5)": {
        "category": "tires", "sku": "TIRE-FAST", "delivery_region": "novosibirsk", "quantity": 11, "order_amount_eur": 990.0, "typical_quantity_median": 4.0,
        "session_duration_sec": 90.0, "product_views": 2, "search_queries": 0, "time_to_order_sec": 72.0, "cart_edits": 0, "checkout_duration_sec": 45.0,
        "payment_attempts": 1, "new_device": True, "ip_region_matches_delivery": False, "orders_sku_region_60m": 2, "unique_buyers_sku_region_60m": 2, "baseline_orders_per_hour": 4.5
    }
}

DEFAULT_PRESET = PRESETS["🟢 Обычная покупка (S1)"]
for k, v in DEFAULT_PRESET.items(): ensure_state(state_key(k), v)
ensure_state("verdict", None)
ensure_state("batch_result", None)

with st.sidebar:
    st.title("🛡️ Ozon Antifraud")
    st.caption("Этап 3: Сквозной сценарий")
    health = api_get("/health")
    if isinstance(health, requests.Response) and health.ok:
        st.success("Backend: online")
    else:
        st.error("Backend недоступен")

tab_sim, tab_batch, tab_log, tab_operator = st.tabs(["🛒 Витрина (Покупатель)", "📊 Аналитика (CSV)", "📜 Журнал", "👨‍💻 Оператор"])

# --- ВКЛАДКА 1: Витрина (Покупатель) ---
with tab_sim:
    left, right = st.columns([1, 1], gap="large")
    
    with left:
        st.subheader("Пресеты")
        cols = st.columns(3)
        for i, (name, data) in enumerate(PRESETS.items()):
            if cols[i % 3].button(name, use_container_width=True, key=f"btn_preset_{i}"):
                for k, v in data.items(): st.session_state[state_key(k)] = v
                st.session_state["verdict"] = None
                st.rerun()

        st.divider()
        st.subheader("Параметры заказа")
        
        st.selectbox("Категория", ["tires", "oil", "brakes"], key=state_key("category"))
        st.selectbox("Регион", ["moscow", "spb", "kazan", "novosibirsk"], key=state_key("delivery_region"))
        
        c1, c2 = st.columns(2)
        c1.number_input("Количество", min_value=1, key=state_key("quantity"))
        c2.number_input("Типичное кол-во", min_value=0.1, key=state_key("typical_quantity_median"))
        
        st.slider("Время до заказа (сек)", 1, 3600, key=state_key("time_to_order_sec"))
        st.slider("Оформление (сек)", 1, 900, key=state_key("checkout_duration_sec"))
        st.slider("Просмотров", 0, 100, key=state_key("product_views"))
        st.slider("Попыток оплаты", 0, 10, key=state_key("payment_attempts"))
        
        c3, c4 = st.columns(2)
        c3.checkbox("Новое устройство", key=state_key("new_device"))
        c4.checkbox("IP совпал", key=state_key("ip_region_matches_delivery"))
        
        st.slider("Заказов за час (товар)", 0, 500, key=state_key("orders_sku_region_60m"))
        st.slider("Покупателей за час", 0, 500, key=state_key("unique_buyers_sku_region_60m"))

        pvz_list = ["ПВЗ-Москва-1", "ПВЗ-Москва-2", "ПВЗ-СПБ-1", "ПВЗ-Казань-1"]
        selected_pvz = st.selectbox("Выберите ПВЗ", pvz_list)

        if st.button("🛒 Оплатить заказ", type="primary", use_container_width=True, key="btn_pay"):
            payload = {k.replace("field_", ""): v for k, v in st.session_state.items() if k.startswith("field_")}
            payload["order_id"] = f"ord_{uuid4().hex[:8]}"
            payload["pickup_point_id"] = selected_pvz
            payload.update({"session_id": "s1", "session_duration_sec": 100, "search_queries": 1, "cart_edits": 1})
            
            with st.spinner("Проверка..."):
                resp = api_post_json("/api/v1/evaluate", payload)
            if isinstance(resp, requests.Response) and resp.ok:
                st.session_state["verdict"] = resp.json()
                st.session_state["current_pvz"] = selected_pvz
            else:
                st.error("Ошибка API")

    with right:
        st.subheader("Статус заказа")
        verdict = st.session_state.get("verdict")
        
        if not verdict:
            st.info("Нажмите «Оплатить заказ».")
        else:
            level = verdict["risk_level"]
            css = f"verdict-{level}"
            
            if level == "low":
                st.markdown(f'<div class="verdict-card {css}"><p class="verdict-title">Заказ оформлен!</p><p class="verdict-sub">Проверка пройдена. Доставка в {st.session_state.get("current_pvz")}.</p></div>', unsafe_allow_html=True)
                if st.button("✅ Завершить", key="btn_finish_low"):
                    api_post_json("/api/v1/buyer/action", {"order_id": verdict["order_id"], "action": "CONFIRM_ORDER", "evaluation": verdict})
                    st.session_state["verdict"] = None
                    st.rerun()

            elif level == "medium":
                st.markdown(f'<div class="verdict-card {css}"><p class="verdict-title">Требуется подтверждение</p><p class="verdict-sub">Подтвердите заказ.</p></div>', unsafe_allow_html=True)
                if st.button("✅ Подтвердить", type="primary", key="btn_confirm_medium"):
                    api_post_json("/api/v1/buyer/action", {"order_id": verdict["order_id"], "action": "CONFIRM_ORDER", "evaluation": verdict})
                    st.success("Отправлено оператору.")
                    st.session_state["verdict"] = None
                    st.rerun()

            elif level == "high":
                st.markdown(f'<div class="verdict-card {css}"><p class="verdict-title">Приостановлено</p><p class="verdict-sub">Заказ удерживается. Требуется дополнительная проверка.</p></div>', unsafe_allow_html=True)
                
                # НОВОЕ: Ввод точного адреса вместо выбора ПВЗ
                new_address = st.text_input("Введите точный адрес доставки", placeholder="г. Москва, ул. Пушкина, д. 1", key="input_new_address")
                
                c1, c2, c3 = st.columns(3)
                
                # Кнопка 1: Доставка на адрес
                if c1.button("🏠 На адрес", use_container_width=True, key="btn_change_addr"):
                    if not new_address.strip():
                        st.error("Пожалуйста, введите адрес!")
                    else:
                        api_post_json("/api/v1/buyer/action", {"order_id": verdict["order_id"], "action": "CHANGE_ADDRESS", "new_address": new_address, "evaluation": verdict})
                        st.warning(f"Адрес изменен на: {new_address}. Заявка отправлена.")
                        st.session_state["verdict"] = None
                        st.rerun()
                        
                # Кнопка 2: 100% предоплата
                if c2.button("💳 100% предоплата", use_container_width=True, key="btn_prepay"):
                    api_post_json("/api/v1/buyer/action", {"order_id": verdict["order_id"], "action": "PREPAY", "evaluation": verdict})
                    st.success("Предоплата успешно внесена! Заказ передан на проверку.")
                    st.session_state["verdict"] = None
                    st.rerun()

                # Кнопка 3: Отмена
                if c3.button("❌ Отменить", use_container_width=True, key="btn_cancel_high"):
                    api_post_json("/api/v1/buyer/action", {"order_id": verdict["order_id"], "action": "CANCEL_ORDER", "evaluation": verdict})
                    st.error("Заказ отменен.")
                    st.session_state["verdict"] = None
                    st.rerun()

            with st.expander("Детали проверки (Скрыто от покупателя)"):
                for r in verdict["reasons"]:
                    st.markdown(f'<div class="reason-item"><div class="reason-code">{r["code"]}</div><div>{r["text"]}</div></div>', unsafe_allow_html=True)

# --- ВКЛАДКА 2: Аналитика (CSV) ---
with tab_batch:
    st.subheader("Пакетная проверка")
    file_content = None
    if st.checkbox("Использовать файл из data/", key="cb_use_local"):
        file_name = st.selectbox("Файл", [p.name for p in DATA_DIR.glob("*.csv")], key="sb_file_select")
        if file_name: file_content = (DATA_DIR / file_name).read_bytes()
    
    if st.button("🚀 Прогнать", type="primary", key="btn_run_batch") and file_content:
        with st.spinner("Обработка..."):
            resp = api_post_file("/api/v1/batch", file_name, file_content)
        if isinstance(resp, requests.Response) and resp.ok:
            st.session_state["batch_result"] = resp.json()
            
    res = st.session_state.get("batch_result")
    if res:
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Всего", res["total"])
        c2.metric("PASS", res["recommendation_distribution"].get("PASS", 0))
        c3.metric("REVIEW", res["recommendation_distribution"].get("REVIEW", 0))
        c4.metric("HOLD", res["recommendation_distribution"].get("HOLD", 0))
        
        if res.get("grouped_spikes"):
            st.write("### Всплески")
            st.dataframe(pd.DataFrame(res["grouped_spikes"]))

# --- ВКЛАДКА 3: Журнал ---
with tab_log:
    st.subheader("Журнал событий (Аудит)")
    resp = api_get("/api/v1/operator/decisions")
    if isinstance(resp, requests.Response) and resp.ok:
        items = resp.json().get("items", [])
        if not items:
            st.info("Журнал пуст.")
        else:
            formatted = []
            for it in items:
                eval_dict = it.get("evaluation") or it.get("system_verdict") or {}
                risk = eval_dict.get("risk_level") if isinstance(eval_dict, dict) else None
                
                formatted.append({
                    "Время": it.get("created_at", "")[:19].replace("T", " "),
                    "Роль": it.get("actor"),
                    "Заказ": it.get("order_id"),
                    "Действие": it.get("decision") or it.get("action"),
                    "Риск": risk,
                    # Теперь отображаем новый адрес в деталях
                    "Детали": it.get("comment") or it.get("new_address") or "—"
                })
            st.dataframe(pd.DataFrame(formatted), use_container_width=True)

# --- ВКЛАДКА 4: Панель Оператора ---
with tab_operator:
    st.subheader("Очередь ручной проверки")
    st.info("Сюда попадают только спорные случаи (Medium/High).")
    
    verdict = st.session_state.get("verdict")
    if verdict and verdict["risk_level"] in ("medium", "high"):
        st.write(f"Текущий заказ: `{verdict['order_id']}` (Риск: {verdict['risk_level']})")
        op_comment = st.text_area("Комментарий", key="txt_op_comment")
        
        c1, c2, c3 = st.columns(3)
        if c1.button("✅ Подтвердить", type="primary", key="btn_op_confirm"):
            api_post_json("/api/v1/operator/decision", {"order_id": verdict["order_id"], "decision": "CONFIRM", "comment": op_comment, "evaluation": verdict})
            st.success("Записано")
        if c2.button("📩 Запросить инфо", key="btn_op_request"):
            api_post_json("/api/v1/operator/decision", {"order_id": verdict["order_id"], "decision": "REQUEST_INFO", "comment": op_comment, "evaluation": verdict})
            st.success("Записано")
        if c3.button("⛔ Отклонить", key="btn_op_reject"):
            if not op_comment: st.error("Нужен комментарий!")
            else:
                api_post_json("/api/v1/operator/decision", {"order_id": verdict["order_id"], "decision": "REJECT", "comment": op_comment, "evaluation": verdict})
                st.success("Записано")
    else:
        st.write("Нет активных заказов. Создайте S3 или S5 на вкладке Витрина.")
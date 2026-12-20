import pandas as pd
import random
from datetime import datetime, timedelta

def create_mock_data(n_rows, split_name):
    data = []
    for i in range(n_rows):
        scenario = random.choice(["S1", "S2", "S3", "S4", "S5"])
        order_id = f"ord_{random.getrandbits(40):010x}"
        
        # Задаем параметры в зависимости от сценария
        if scenario == "S1": # Обычная покупка
            qty, views, time_to, checkout, attempts = random.randint(1, 5), random.randint(3, 12), random.randint(240, 1200), random.randint(60, 300), 1
            new_device, ip_match = False, True
            orders_60m, buyers_60m = random.randint(1, 5), random.randint(1, 5)
        elif scenario == "S2": # Крупный B2B
            qty, views, time_to, checkout, attempts = random.randint(20, 40), random.randint(5, 15), random.randint(300, 1500), random.randint(120, 600), 1
            new_device, ip_match = False, True
            orders_60m, buyers_60m = random.randint(1, 4), random.randint(1, 4)
        elif scenario == "S3": # Бот-атака
            qty, views, time_to, checkout, attempts = random.randint(48, 200), random.randint(1, 2), random.randint(25, 88), random.randint(8, 30), random.randint(2, 3)
            new_device, ip_match = True, random.choice([True, False])
            orders_60m, buyers_60m = random.randint(8, 15), random.randint(1, 3)
        elif scenario == "S4": # Честный всплеск
            qty, views, time_to, checkout, attempts = random.randint(2, 8), random.randint(3, 10), random.randint(120, 600), random.randint(60, 180), 1
            new_device, ip_match = False, True
            orders_60m, buyers_60m = random.randint(24, 64), random.randint(20, 60)
        else: # S5 Спорный
            qty, views, time_to, checkout, attempts = random.randint(4, 12), random.randint(1, 3), random.randint(60, 150), random.randint(30, 120), 1
            new_device, ip_match = random.choice([True, False]), random.choice([True, False])
            orders_60m, buyers_60m = random.randint(1, 5), random.randint(1, 5)

        data.append({
            "order_id": order_id,
            "session_id": f"sess_{random.getrandbits(30):08x}",
            "created_at": (datetime.now() - timedelta(minutes=random.randint(1, 1440))).isoformat(),
            "split": split_name,
            "session_duration_sec": time_to + checkout + 10,
            "product_views": views,
            "search_queries": random.randint(0, 3),
            "time_to_order_sec": time_to,
            "cart_edits": random.randint(0, 3),
            "checkout_duration_sec": checkout,
            "payment_attempts": attempts,
            "new_device": new_device,
            "ip_region_matches_delivery": ip_match,
            "category": random.choice(["tires", "oil", "brakes"]),
            "sku": f"SKU-{random.randint(1000, 9999)}",
            "delivery_region": random.choice(["moscow", "spb", "kazan"]),
            "quantity": qty,
            "order_amount_eur": float(qty * random.randint(50, 120)),
            "typical_quantity_median": 4.0,
            "orders_sku_region_60m": orders_60m,
            "unique_buyers_sku_region_60m": buyers_60m,
            "baseline_orders_per_hour": 4.5
        })
    return pd.DataFrame(data)

# Генерируем файлы
tune_df = create_mock_data(140, "tune")
holdout_df = create_mock_data(60, "holdout")

tune_df.to_csv("data/tune.csv", index=False)
holdout_df.to_csv("data/holdout.csv", index=False)
print("Данные успешно созданы в папке data/!")
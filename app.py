from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data/processed"
FRONTEND_DIR = ROOT / "frontend"

METHOD_AR = {
    "cash": "كاش",
    "instapay": "إنستاباي",
    "wallet": "محفظة",
}
STATUS_AR = {
    "NEW": "جديدة",
    "CANCELLED": "ملغاة",
    "DELIVERED": "تم التسليم",
}
PAY_STATUS_AR = {
    "PAID": "مدفوعة",
    "PARTIAL": "جزئية",
    "UNPAID": "غير مدفوعة",
}


def _parse_dt(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, utc=True, errors="coerce")


def load_data() -> dict[str, pd.DataFrame]:
    customers = pd.read_csv(DATA_DIR / "customers_processed.csv")
    products = pd.read_csv(DATA_DIR / "products_processed.csv")
    invoices = pd.read_csv(DATA_DIR / "invoices_processed.csv")
    items = pd.read_csv(DATA_DIR / "invoice_items_processed.csv")
    payments = pd.read_csv(DATA_DIR / "payments_processed.csv")

    customers["created_at"] = _parse_dt(customers["created_at"])
    products["created_at"] = _parse_dt(products["created_at"])
    invoices["created_at"] = _parse_dt(invoices["created_at"])
    invoices["updated_at"] = _parse_dt(invoices["updated_at"])
    payments["paid_at"] = _parse_dt(payments["paid_at"])

    for col in (
        "subtotal",
        "discount_amount",
        "total",
        "paid_amount",
        "remaining_amount",
        "shipping_price",
    ):
        invoices[col] = pd.to_numeric(invoices[col], errors="coerce").fillna(0)

    for col in ("quantity", "unit_sale_price", "unit_cost_price", "line_total"):
        items[col] = pd.to_numeric(items[col], errors="coerce").fillna(0)

    payments["amount"] = pd.to_numeric(payments["amount"], errors="coerce").fillna(0)
    items["product_id"] = pd.to_numeric(items["product_id"], errors="coerce")

    return {
        "customers": customers,
        "products": products,
        "invoices": invoices,
        "items": items,
        "payments": payments,
    }


DATA = load_data()

app = FastAPI(title="لوحة أميرة", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def active_invoices() -> pd.DataFrame:
    inv = DATA["invoices"]
    return inv[inv["status"].str.upper() != "CANCELLED"].copy()


def filter_by_range(
    df: pd.DataFrame, col: str, start: str | None, end: str | None
) -> pd.DataFrame:
    out = df
    if start:
        start_ts = pd.Timestamp(start, tz="UTC")
        out = out[out[col] >= start_ts]
    if end:
        end_ts = pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1)
        out = out[out[col] < end_ts]
    return out


def round_money(value: float) -> float:
    return round(float(value or 0), 2)


@app.get("/api/summary")
def summary(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> dict[str, Any]:
    inv_all = filter_by_range(DATA["invoices"], "created_at", start, end)
    inv = inv_all[inv_all["status"].str.upper() != "CANCELLED"]
    cancelled = inv_all[inv_all["status"].str.upper() == "CANCELLED"]
    pay = filter_by_range(DATA["payments"], "paid_at", start, end)

    items = DATA["items"]
    items_active = items[items["invoice_id"].isin(inv["id"])]
    profit = (
        items_active["quantity"]
        * (items_active["unit_sale_price"] - items_active["unit_cost_price"])
    ).sum()

    customers = DATA["customers"]
    if start or end:
        customer_count = int(inv["customer_id"].nunique())
    else:
        customer_count = int(len(customers))

    return {
        "revenue": round_money(inv["total"].sum()),
        "paid": round_money(inv["paid_amount"].sum()),
        "outstanding": round_money(inv["remaining_amount"].sum()),
        "discounts": round_money(inv["discount_amount"].sum()),
        "profit": round_money(profit),
        "invoices": int(len(inv)),
        "cancelled": int(len(cancelled)),
        "customers": customer_count,
        "products": int(len(DATA["products"])),
        "payments": int(len(pay)),
        "avg_invoice": round_money(inv["total"].mean() if len(inv) else 0),
        "collection_rate": round_money(
            (inv["paid_amount"].sum() / inv["total"].sum() * 100) if inv["total"].sum() else 0
        ),
    }


@app.get("/api/sales-trend")
def sales_trend(
    granularity: str = Query(default="day"),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    inv = filter_by_range(active_invoices(), "created_at", start, end)
    if inv.empty:
        return []
    freq = {"day": "D", "week": "W-SAT", "month": "MS"}.get(granularity, "D")
    grouped = (
        inv.set_index("created_at")
        .groupby(pd.Grouper(freq=freq))
        .agg(revenue=("total", "sum"), invoices=("id", "count"), paid=("paid_amount", "sum"))
        .reset_index()
    )
    grouped = grouped[grouped["invoices"] > 0]
    return [
        {
            "date": row["created_at"].strftime("%Y-%m-%d"),
            "label": row["created_at"].strftime("%d/%m"),
            "revenue": round_money(row["revenue"]),
            "paid": round_money(row["paid"]),
            "invoices": int(row["invoices"]),
        }
        for _, row in grouped.iterrows()
    ]


@app.get("/api/payments-by-method")
def payments_by_method(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    pay = filter_by_range(DATA["payments"], "paid_at", start, end)
    grouped = pay.groupby("method", dropna=False)["amount"].agg(["sum", "count"]).reset_index()
    return [
        {
            "method": METHOD_AR.get(str(row["method"]).lower(), str(row["method"])),
            "key": str(row["method"]),
            "amount": round_money(row["sum"]),
            "count": int(row["count"]),
        }
        for _, row in grouped.iterrows()
    ]


@app.get("/api/invoice-status")
def invoice_status(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> dict[str, list[dict[str, Any]]]:
    inv = filter_by_range(DATA["invoices"], "created_at", start, end)
    status = inv.groupby("status").agg(count=("id", "count"), total=("total", "sum")).reset_index()
    pay_status = (
        inv.groupby("payment_status")
        .agg(count=("id", "count"), total=("total", "sum"), remaining=("remaining_amount", "sum"))
        .reset_index()
    )
    return {
        "status": [
            {
                "key": str(row["status"]),
                "label": STATUS_AR.get(str(row["status"]), str(row["status"])),
                "count": int(row["count"]),
                "total": round_money(row["total"]),
            }
            for _, row in status.iterrows()
        ],
        "payment_status": [
            {
                "key": str(row["payment_status"]),
                "label": PAY_STATUS_AR.get(str(row["payment_status"]), str(row["payment_status"])),
                "count": int(row["count"]),
                "total": round_money(row["total"]),
                "remaining": round_money(row["remaining"]),
            }
            for _, row in pay_status.iterrows()
        ],
    }


@app.get("/api/top-products")
def top_products(
    limit: int = Query(default=10, ge=1, le=50),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    inv = filter_by_range(active_invoices(), "created_at", start, end)
    items = DATA["items"][DATA["items"]["invoice_id"].isin(inv["id"])].copy()
    if items.empty:
        return []
    items["name_key"] = items["product_name"].fillna("بدون اسم").astype(str).str.strip()
    grouped = (
        items.groupby("name_key", as_index=False)
        .agg(quantity=("quantity", "sum"), revenue=("line_total", "sum"), lines=("id", "count"))
        .sort_values("revenue", ascending=False)
        .head(limit)
    )
    return [
        {
            "name": row["name_key"][:80],
            "quantity": round_money(row["quantity"]),
            "revenue": round_money(row["revenue"]),
            "lines": int(row["lines"]),
        }
        for _, row in grouped.iterrows()
    ]


@app.get("/api/top-customers")
def top_customers(
    limit: int = Query(default=10, ge=1, le=50),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    inv = filter_by_range(active_invoices(), "created_at", start, end)
    customers = DATA["customers"][["id", "name", "phone"]].rename(columns={"id": "customer_id"})
    merged = inv.merge(customers, on="customer_id", how="left")
    grouped = (
        merged.groupby(["customer_id", "name", "phone"], dropna=False)
        .agg(
            invoices=("id", "count"),
            revenue=("total", "sum"),
            paid=("paid_amount", "sum"),
            remaining=("remaining_amount", "sum"),
        )
        .reset_index()
        .sort_values("revenue", ascending=False)
        .head(limit)
    )
    return [
        {
            "id": int(row["customer_id"]) if pd.notna(row["customer_id"]) else None,
            "name": row["name"] if pd.notna(row["name"]) else "عميل غير معروف",
            "phone": row["phone"] if pd.notna(row["phone"]) else "",
            "invoices": int(row["invoices"]),
            "revenue": round_money(row["revenue"]),
            "paid": round_money(row["paid"]),
            "remaining": round_money(row["remaining"]),
        }
        for _, row in grouped.iterrows()
    ]


@app.get("/api/sales-by-person")
def sales_by_person(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    inv = filter_by_range(active_invoices(), "created_at", start, end)
    grouped = (
        inv.groupby("sales_person_id", dropna=False)
        .agg(invoices=("id", "count"), revenue=("total", "sum"), paid=("paid_amount", "sum"))
        .reset_index()
        .sort_values("revenue", ascending=False)
    )
    return [
        {
            "id": int(row["sales_person_id"]) if pd.notna(row["sales_person_id"]) else None,
            "name": f"مندوب {int(row['sales_person_id'])}"
            if pd.notna(row["sales_person_id"])
            else "غير محدد",
            "invoices": int(row["invoices"]),
            "revenue": round_money(row["revenue"]),
            "paid": round_money(row["paid"]),
        }
        for _, row in grouped.iterrows()
    ]


@app.get("/api/recent-invoices")
def recent_invoices(
    limit: int = Query(default=15, ge=1, le=100),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    inv = filter_by_range(DATA["invoices"], "created_at", start, end)
    customers = DATA["customers"][["id", "name"]].rename(columns={"id": "customer_id", "name": "customer_name"})
    merged = inv.merge(customers, on="customer_id", how="left").sort_values(
        "created_at", ascending=False
    )
    rows = merged.head(limit)
    return [
        {
            "id": int(row["id"]),
            "number": row["number"],
            "customer": row["customer_name"] if pd.notna(row["customer_name"]) else "—",
            "status": STATUS_AR.get(str(row["status"]), str(row["status"])),
            "status_key": str(row["status"]),
            "payment_status": PAY_STATUS_AR.get(str(row["payment_status"]), str(row["payment_status"])),
            "payment_key": str(row["payment_status"]),
            "total": round_money(row["total"]),
            "paid": round_money(row["paid_amount"]),
            "remaining": round_money(row["remaining_amount"]),
            "created_at": row["created_at"].strftime("%Y-%m-%d %H:%M")
            if pd.notna(row["created_at"])
            else "",
        }
        for _, row in rows.iterrows()
    ]


@app.get("/api/outstanding")
def outstanding(
    limit: int = Query(default=15, ge=1, le=100),
) -> list[dict[str, Any]]:
    inv = active_invoices()
    inv = inv[inv["remaining_amount"] > 0].copy()
    customers = DATA["customers"][["id", "name", "phone"]].rename(
        columns={"id": "customer_id", "name": "customer_name"}
    )
    merged = inv.merge(customers, on="customer_id", how="left").sort_values(
        "remaining_amount", ascending=False
    )
    rows = merged.head(limit)
    return [
        {
            "number": row["number"],
            "customer": row["customer_name"] if pd.notna(row["customer_name"]) else "—",
            "phone": row["phone"] if pd.notna(row["phone"]) else "",
            "total": round_money(row["total"]),
            "paid": round_money(row["paid_amount"]),
            "remaining": round_money(row["remaining_amount"]),
            "payment_status": PAY_STATUS_AR.get(str(row["payment_status"]), str(row["payment_status"])),
            "created_at": row["created_at"].strftime("%Y-%m-%d")
            if pd.notna(row["created_at"])
            else "",
        }
        for _, row in rows.iterrows()
    ]


WEEKDAYS_AR = {
    0: "الاثنين",
    1: "الثلاثاء",
    2: "الأربعاء",
    3: "الخميس",
    4: "الجمعة",
    5: "السبت",
    6: "الأحد",
}


def contains_text(series: pd.Series, query: str) -> pd.Series:
    return series.fillna("").astype(str).str.contains(query, case=False, na=False)


@app.get("/api/insights")
def insights(
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> dict[str, Any]:
    inv_all = filter_by_range(DATA["invoices"], "created_at", start, end)
    inv = inv_all[inv_all["status"].str.upper() != "CANCELLED"].copy()
    cancelled = inv_all[inv_all["status"].str.upper() == "CANCELLED"]
    pay = filter_by_range(DATA["payments"], "paid_at", start, end)
    items = DATA["items"][DATA["items"]["invoice_id"].isin(inv["id"])].copy()

    weekday = (
        inv.assign(weekday=inv["created_at"].dt.dayofweek)
        .groupby("weekday")
        .agg(invoices=("id", "count"), revenue=("total", "sum"))
        .reindex(range(7), fill_value=0)
        .reset_index()
    )
    weekday_rows = [
        {
            "key": int(row["weekday"]),
            "label": WEEKDAYS_AR[int(row["weekday"])],
            "invoices": int(row["invoices"]),
            "revenue": round_money(row["revenue"]),
        }
        for _, row in weekday.iterrows()
    ]

    bins = [0, 250, 1000, 3000, 7000, float("inf")]
    labels = ["حتى 250", "250–1000", "1000–3000", "3000–7000", "أكثر من 7000"]
    inv["size_bucket"] = pd.cut(inv["total"], bins=bins, labels=labels, right=True)
    sizes = (
        inv.groupby("size_bucket", observed=False)
        .agg(count=("id", "count"), revenue=("total", "sum"))
        .reset_index()
    )
    size_rows = [
        {
            "label": str(row["size_bucket"]),
            "count": int(row["count"]),
            "revenue": round_money(row["revenue"]),
        }
        for _, row in sizes.iterrows()
    ]

    freq = inv.groupby("customer_id").size()
    returning_ids = set(freq[freq > 1].index)
    new_ids = set(freq[freq == 1].index)
    returning_rev = inv[inv["customer_id"].isin(returning_ids)]["total"].sum()
    new_rev = inv[inv["customer_id"].isin(new_ids)]["total"].sum()

    customer_rev = inv.groupby("customer_id")["total"].sum().sort_values(ascending=False)
    top10_share = (
        customer_rev.head(10).sum() / customer_rev.sum() * 100 if customer_rev.sum() else 0
    )

    discounts = (
        inv[inv["discount_amount"] > 0]
        .assign(reason=lambda d: d["discount_reason"].fillna("بدون سبب").astype(str).str.strip())
        .groupby("reason")
        .agg(count=("id", "count"), amount=("discount_amount", "sum"))
        .reset_index()
        .sort_values("amount", ascending=False)
        .head(8)
    )

    cancels = (
        cancelled.assign(reason=lambda d: d["cancel_reason"].fillna("بدون سبب").astype(str).str.strip())
        .groupby("reason")
        .agg(count=("id", "count"), amount=("total", "sum"))
        .reset_index()
        .sort_values("amount", ascending=False)
        .head(8)
    )

    merged_pay = pay.merge(
        DATA["invoices"][["id", "created_at"]].rename(columns={"id": "invoice_id", "created_at": "inv_at"}),
        on="invoice_id",
        how="left",
    )
    lag_days = (merged_pay["paid_at"] - merged_pay["inv_at"]).dt.total_seconds() / 86400
    lag_days = lag_days.dropna()

    items["margin"] = items["quantity"] * (items["unit_sale_price"] - items["unit_cost_price"])
    below_cost = items[items["unit_cost_price"] > items["unit_sale_price"]]
    missing_cost = items[items["unit_cost_price"] <= 0]

    alerts: list[str] = []
    if inv["remaining_amount"].sum() > 0:
        alerts.append(
            f"مستحقات مفتوحة بقيمة {round_money(inv['remaining_amount'].sum()):,.0f} ج.م عبر {int((inv['remaining_amount'] > 0).sum())} فاتورة."
        )
    alerts.append(f"أكبر 10 عملاء يمثلون {top10_share:.0f}% من الإيرادات.")
    if len(cancelled):
        alerts.append(f"تم إلغاء {len(cancelled)} فاتورة بإجمالي {round_money(cancelled['total'].sum()):,.0f} ج.م.")
    if len(below_cost):
        alerts.append(f"{len(below_cost)} بند بيع بسعر أقل من التكلفة.")
    cash = pay[pay["method"].astype(str).str.lower() == "cash"]["amount"].sum()
    if pay["amount"].sum():
        alerts.append(f"الكاش يمثل {cash / pay['amount'].sum() * 100:.0f}% من التحصيل.")
    if len(missing_cost):
        alerts.append(f"{len(missing_cost)} بند بدون تكلفة مسجّلة — الربح تقديري فقط.")

    return {
        "weekday": weekday_rows,
        "sizes": size_rows,
        "customers": {
            "unique": int(inv["customer_id"].nunique()),
            "new": int(len(new_ids)),
            "returning": int(len(returning_ids)),
            "new_revenue": round_money(new_rev),
            "returning_revenue": round_money(returning_rev),
            "top10_share": round_money(top10_share),
        },
        "discounts": [
            {"reason": row["reason"], "count": int(row["count"]), "amount": round_money(row["amount"])}
            for _, row in discounts.iterrows()
        ],
        "cancels": [
            {"reason": row["reason"], "count": int(row["count"]), "amount": round_money(row["amount"])}
            for _, row in cancels.iterrows()
        ],
        "collection": {
            "avg_days": round_money(lag_days.mean() if len(lag_days) else 0),
            "median_days": round_money(lag_days.median() if len(lag_days) else 0),
            "same_day_rate": round_money((lag_days <= 1).mean() * 100 if len(lag_days) else 0),
        },
        "margin": {
            "estimated": round_money(items["margin"].sum()),
            "below_cost_lines": int(len(below_cost)),
            "missing_cost_lines": int(len(missing_cost)),
        },
        "alerts": alerts,
    }


@app.get("/api/customers-page")
def customers_page(
    q: str = Query(default=""),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> dict[str, Any]:
    inv = filter_by_range(active_invoices(), "created_at", start, end)
    customers = DATA["customers"].copy()
    stats = (
        inv.groupby("customer_id")
        .agg(
            invoices=("id", "count"),
            revenue=("total", "sum"),
            paid=("paid_amount", "sum"),
            remaining=("remaining_amount", "sum"),
            last_order=("created_at", "max"),
        )
        .reset_index()
    )
    merged = customers.merge(stats, left_on="id", right_on="customer_id", how="left")
    merged["invoices"] = merged["invoices"].fillna(0).astype(int)
    for col in ("revenue", "paid", "remaining"):
        merged[col] = merged[col].fillna(0)
    if q.strip():
        needle = q.strip()
        merged = merged[
            contains_text(merged["name"], needle)
            | contains_text(merged["phone"], needle)
            | contains_text(merged["notes"], needle)
        ]
    name_counts = DATA["customers"]["name"].fillna("").value_counts()
    merged["duplicate_name"] = merged["name"].map(lambda n: int(name_counts.get(n, 0) > 1) if n else 0)
    rows = merged.sort_values(["revenue", "id"], ascending=[False, True])
    max_date = DATA["invoices"]["created_at"].max()
    quality = {
        "missing_email": int(customers["email"].isna().sum() + (customers["email"].fillna("") == "").sum()),
        "invalid_email": int(
            customers["email"].fillna("").astype(str).str.contains(r"invalid|email\?|example", case=False).sum()
        ),
        "duplicate_names": int((name_counts > 1).sum()),
        "with_notes": int(customers["notes"].fillna("").astype(str).str.strip().ne("").sum()),
        "archived": int(customers["archived"].astype(str).str.lower().eq("true").sum()),
    }
    return {
        "quality": quality,
        "rows": [
            {
                "id": int(row["id"]),
                "name": row["name"] if pd.notna(row["name"]) else "—",
                "phone": row["phone"] if pd.notna(row["phone"]) else "",
                "email": row["email"] if pd.notna(row["email"]) else "",
                "notes": row["notes"] if pd.notna(row["notes"]) else "",
                "invoices": int(row["invoices"]),
                "revenue": round_money(row["revenue"]),
                "remaining": round_money(row["remaining"]),
                "last_order": row["last_order"].strftime("%Y-%m-%d") if pd.notna(row["last_order"]) else "",
                "days_since": int((max_date - row["last_order"]).days) if pd.notna(row["last_order"]) else None,
                "duplicate_name": bool(row["duplicate_name"]),
            }
            for _, row in rows.iterrows()
        ],
    }


@app.get("/api/products-page")
def products_page(
    q: str = Query(default=""),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> dict[str, Any]:
    inv = filter_by_range(active_invoices(), "created_at", start, end)
    items = DATA["items"][DATA["items"]["invoice_id"].isin(inv["id"])].copy()
    items["name_key"] = items["product_name"].fillna("بدون اسم").astype(str).str.strip()
    sold = (
        items.groupby("name_key")
        .agg(
            quantity=("quantity", "sum"),
            revenue=("line_total", "sum"),
            cost=("unit_cost_price", "mean"),
            sale=("unit_sale_price", "mean"),
            lines=("id", "count"),
        )
        .reset_index()
    )
    sold["margin"] = sold["revenue"] - (sold["quantity"] * sold["cost"].fillna(0))
    catalog = DATA["products"].copy()
    sold_names = set(sold["name_key"]) if len(sold) else set()
    never_sold = int((~DATA["products"]["name"].isin(sold_names)).sum())
    stats = {
        "catalog": int(len(DATA["products"])),
        "sold_names": int(len(sold_names)),
        "never_sold": never_sold,
        "negative_margin": int((sold["margin"] < 0).sum()) if len(sold) else 0,
    }
    if q.strip():
        needle = q.strip()
        sold = sold[contains_text(sold["name_key"], needle)]
        catalog = catalog[contains_text(catalog["name"], needle) | contains_text(catalog["sku"], needle)]
    rows = sold.sort_values("revenue", ascending=False).head(80)
    low_margin = sold[sold["margin"] < 0].sort_values("margin").head(10)
    return {
        "stats": stats,
        "rows": [
            {
                "name": row["name_key"][:90],
                "quantity": round_money(row["quantity"]),
                "revenue": round_money(row["revenue"]),
                "margin": round_money(row["margin"]),
                "lines": int(row["lines"]),
            }
            for _, row in rows.iterrows()
        ],
        "low_margin": [
            {
                "name": row["name_key"][:90],
                "margin": round_money(row["margin"]),
                "revenue": round_money(row["revenue"]),
            }
            for _, row in low_margin.iterrows()
        ],
        "catalog_sample": [
            {
                "sku": row["sku"] if pd.notna(row["sku"]) else "",
                "name": row["name"] if pd.notna(row["name"]) else "",
                "sale_price": round_money(row["sale_price"]),
                "cost_price": round_money(row["cost_price"]),
                "active": bool(row["active"]),
            }
            for _, row in catalog.sort_values("id").head(40).iterrows()
        ],
    }


@app.get("/api/invoices-page")
def invoices_page(
    q: str = Query(default=""),
    payment_status: str = Query(default=""),
    status: str = Query(default=""),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    inv = filter_by_range(DATA["invoices"], "created_at", start, end)
    customers = DATA["customers"][["id", "name"]].rename(
        columns={"id": "customer_id", "name": "customer_name"}
    )
    merged = inv.merge(customers, on="customer_id", how="left")
    if payment_status:
        merged = merged[merged["payment_status"].astype(str).str.upper() == payment_status.upper()]
    if status:
        merged = merged[merged["status"].astype(str).str.upper() == status.upper()]
    if q.strip():
        needle = q.strip()
        merged = merged[
            contains_text(merged["number"], needle) | contains_text(merged["customer_name"], needle)
        ]
    merged = merged.sort_values("created_at", ascending=False)
    return [
        {
            "id": int(row["id"]),
            "number": row["number"],
            "customer": row["customer_name"] if pd.notna(row["customer_name"]) else "—",
            "status": STATUS_AR.get(str(row["status"]), str(row["status"])),
            "status_key": str(row["status"]),
            "payment_status": PAY_STATUS_AR.get(str(row["payment_status"]), str(row["payment_status"])),
            "payment_key": str(row["payment_status"]),
            "total": round_money(row["total"]),
            "paid": round_money(row["paid_amount"]),
            "remaining": round_money(row["remaining_amount"]),
            "discount": round_money(row["discount_amount"]),
            "salesperson": f"مندوب {int(row['sales_person_id'])}"
            if pd.notna(row["sales_person_id"])
            else "—",
            "created_at": row["created_at"].strftime("%Y-%m-%d %H:%M") if pd.notna(row["created_at"]) else "",
        }
        for _, row in merged.iterrows()
    ]


@app.get("/api/payments-page")
def payments_page(
    q: str = Query(default=""),
    method: str = Query(default=""),
    start: str | None = Query(default=None),
    end: str | None = Query(default=None),
) -> dict[str, Any]:
    pay = filter_by_range(DATA["payments"], "paid_at", start, end)
    invoices = DATA["invoices"][["id", "number", "customer_id"]].rename(columns={"id": "invoice_id"})
    customers = DATA["customers"][["id", "name"]].rename(columns={"id": "customer_id"})
    merged = pay.merge(invoices, on="invoice_id", how="left").merge(customers, on="customer_id", how="left")
    if method:
        merged = merged[merged["method"].astype(str).str.lower() == method.lower()]
    if q.strip():
        needle = q.strip()
        merged = merged[
            contains_text(merged["receipt_number"], needle)
            | contains_text(merged["number"], needle)
            | contains_text(merged["name"], needle)
        ]
    daily = (
        merged.set_index("paid_at")
        .groupby(pd.Grouper(freq="D"))
        .agg(amount=("amount", "sum"), count=("id", "count"))
        .reset_index()
    )
    daily = daily[daily["count"] > 0]
    largest = merged.sort_values("amount", ascending=False).head(12)
    recent = merged.sort_values("paid_at", ascending=False).head(80)
    return {
        "daily": [
            {
                "date": row["paid_at"].strftime("%Y-%m-%d"),
                "label": row["paid_at"].strftime("%d/%m"),
                "amount": round_money(row["amount"]),
                "count": int(row["count"]),
            }
            for _, row in daily.iterrows()
        ],
        "largest": [
            {
                "receipt": row["receipt_number"],
                "invoice": row["number"] if pd.notna(row["number"]) else "—",
                "customer": row["name"] if pd.notna(row["name"]) else "—",
                "method": METHOD_AR.get(str(row["method"]).lower(), str(row["method"])),
                "amount": round_money(row["amount"]),
                "paid_at": row["paid_at"].strftime("%Y-%m-%d %H:%M") if pd.notna(row["paid_at"]) else "",
            }
            for _, row in largest.iterrows()
        ],
        "rows": [
            {
                "receipt": row["receipt_number"],
                "invoice": row["number"] if pd.notna(row["number"]) else "—",
                "customer": row["name"] if pd.notna(row["name"]) else "—",
                "method": METHOD_AR.get(str(row["method"]).lower(), str(row["method"])),
                "method_key": str(row["method"]),
                "amount": round_money(row["amount"]),
                "paid_at": row["paid_at"].strftime("%Y-%m-%d %H:%M") if pd.notna(row["paid_at"]) else "",
            }
            for _, row in recent.iterrows()
        ],
    }


@app.get("/api/meta")
def meta() -> dict[str, Any]:
    inv = DATA["invoices"]
    return {
        "min_date": inv["created_at"].min().strftime("%Y-%m-%d"),
        "max_date": inv["created_at"].max().strftime("%Y-%m-%d"),
        "generated_at": datetime.utcnow().isoformat(timespec="seconds") + "Z",
    }


app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(FRONTEND_DIR / "index.html")

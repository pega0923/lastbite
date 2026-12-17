"""LastBite FastAPI 웹 애플리케이션 (포트 60000~60999 실행용)."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode

import psycopg
from fastapi import FastAPI, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from .auction import create_auction_with_tiers, search_open_auctions
from .batch import apply_scheduled_price_drop
from .bid import place_bid_and_issue_pickup
from .db import get_connection
from .errors import LastBiteError
from .order import process_noshow_and_relist, verify_pickup_code
from .report import get_store_waste_savings_report

BASE_DIR = Path(__file__).resolve().parents[2]
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))

app = FastAPI(title="LastBite — 마감 임박 식품 역경매 플랫폼")


def _redirect(tab: str = "market", msg: str = "", msg_type: str = "ok") -> RedirectResponse:
    params = {"tab": tab}
    if msg:
        params["msg"] = msg
        params["msg_type"] = msg_type
    return RedirectResponse(url=f"/?{urlencode(params)}", status_code=303)


@app.get("/", response_class=HTMLResponse)
def index(
    request: Request,
    tab: str = Query(default="market"),
    district: str | None = Query(default=None),
    category: str | None = Query(default=None),
    max_price: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    days: int = Query(default=30, ge=1, le=365),
    msg: str | None = Query(default=None),
    msg_type: str = Query(default="ok"),
):
    max_price_int = int(max_price) if max_price and max_price.strip().isdigit() else None
    limit = 12
    offset = (page - 1) * limit

    end_dt = datetime.now(timezone.utc) + timedelta(days=1)
    start_dt = end_dt - timedelta(days=days + 1)

    with get_connection() as conn:
        auctions = search_open_auctions(
            conn,
            district=district,
            category=category,
            max_price=max_price_int,
            limit=limit,
            offset=offset,
        )
        report_rows = get_store_waste_savings_report(
            conn, start_dt.isoformat(), end_dt.isoformat(), district=district
        )
        with conn.cursor() as cur:
            cur.execute(
                "SELECT user_id, name, role, noshow_count, is_suspended "
                "FROM users WHERE user_id <= 10 ORDER BY user_id;"
            )
            demo_users = list(cur.fetchall())

            cur.execute(
                "SELECT store_id, owner_id, store_name, category, district "
                "FROM stores ORDER BY store_id;"
            )
            stores = list(cur.fetchall())

            cur.execute(
                """
                SELECT o.order_id, o.user_id, u.name AS user_name, o.auction_id,
                       a.title, s.store_name, s.owner_id, o.quantity, o.total_price,
                       o.order_status, pc.code_value, o.ordered_at
                FROM orders o
                JOIN users u ON u.user_id = o.user_id
                JOIN auctions a ON a.auction_id = o.auction_id
                JOIN stores s ON s.store_id = a.store_id
                LEFT JOIN pickup_codes pc ON pc.order_id = o.order_id
                WHERE o.order_status = 'CONFIRMED'
                ORDER BY o.ordered_at DESC
                LIMIT 15;
                """
            )
            confirmed_orders = list(cur.fetchall())

    total_saved_kg = sum(float(r["saved_kg"]) for r in report_rows)
    total_sales = sum(int(r["total_sales"]) for r in report_rows)
    total_picked_up = sum(int(r["picked_up_orders"]) for r in report_rows)

    return templates.TemplateResponse(
        request=request,
        name="index.html",
        context={
            "tab": tab,
            "district": district or "",
            "category": category or "",
            "max_price": max_price or "",
            "page": page,
            "days": days,
            "msg": msg,
            "msg_type": msg_type,
            "auctions": auctions,
            "demo_users": demo_users,
            "stores": stores,
            "confirmed_orders": confirmed_orders,
            "report_rows": report_rows,
            "total_saved_kg": round(total_saved_kg, 2),
            "total_sales": total_sales,
            "total_picked_up": total_picked_up,
        },
    )


@app.post("/bid")
def web_place_bid(
    user_id: int = Form(...),
    auction_id: int = Form(...),
    qty: int = Form(1),
    expected_price: int = Form(...),
    simulate_error: bool = Form(False),
):
    try:
        with get_connection(psycopg.IsolationLevel.REPEATABLE_READ) as conn:
            res = place_bid_and_issue_pickup(
                conn,
                user_id=user_id,
                auction_id=auction_id,
                qty=qty,
                expected_price=expected_price,
                simulate_error=simulate_error,
            )
        return _redirect(
            "market",
            f"낙찰 성공! 주문 #{res['order_id']} | 결제금액 {res['total_price']:,}원 | 픽업 코드: {res['pickup_code']}",
            "ok",
        )
    except (LastBiteError, psycopg.Error, ValueError) as exc:
        return _redirect("market", f"낙찰 실패 (ROLLBACK): {exc}", "err")


@app.post("/owner/auction")
def web_create_auction(
    owner_id: int = Form(...),
    store_id: int = Form(...),
    title: str = Form(...),
    weight_grams: int = Form(...),
    original_price: int = Form(...),
    start_price: int = Form(...),
    step2_price: int = Form(...),
    step3_price: int = Form(...),
    total_qty: int = Form(...),
    hours_until_deadline: int = Form(4),
):
    now = datetime.now(timezone.utc)
    deadline = (now + timedelta(hours=hours_until_deadline)).isoformat()
    tiers = [
        {"step_no": 1, "effective_at": now.isoformat(), "tier_price": start_price},
        {"step_no": 2, "effective_at": (now + timedelta(minutes=30)).isoformat(), "tier_price": step2_price},
        {"step_no": 3, "effective_at": (now + timedelta(hours=1)).isoformat(), "tier_price": step3_price},
    ]
    payload = {
        "title": title,
        "weight_grams": weight_grams,
        "original_price": original_price,
        "start_price": start_price,
        "total_qty": total_qty,
        "pickup_deadline": deadline,
    }
    try:
        with get_connection() as conn:
            aid = create_auction_with_tiers(conn, owner_id, store_id, payload, tiers)
        return _redirect("owner", f"역경매 등록 완료 (auction_id={aid}, 가격 단계 3건 저장)", "ok")
    except (LastBiteError, psycopg.Error, ValueError) as exc:
        return _redirect("owner", f"역경매 등록 실패: {exc}", "err")


@app.post("/owner/price-drop")
def web_price_drop():
    try:
        with get_connection() as conn:
            items = apply_scheduled_price_drop(conn)
        if not items:
            return _redirect("owner", "현재 시각 기준으로 가격 인하 대상 역경매가 없습니다.", "ok")
        summary = ", ".join(f"#{i['auction_id']}({i['old_price']:,}→{i['new_price']:,}원)" for i in items)
        return _redirect("owner", f"자동 가격 인하 {len(items)}건 반영: {summary}", "ok")
    except Exception as exc:
        return _redirect("owner", f"가격 인하 배치 오류: {exc}", "err")


@app.post("/owner/verify-pickup")
def web_verify_pickup(
    owner_id: int = Form(...),
    code_value: str = Form(...),
):
    try:
        with get_connection() as conn:
            res = verify_pickup_code(conn, owner_id, code_value)
        return _redirect(
            "owner",
            f"픽업 인증 완료! 주문 #{res['order_id']} (코드 {res['code_value']}) → PICKED_UP",
            "ok",
        )
    except (LastBiteError, psycopg.Error, ValueError) as exc:
        return _redirect("owner", f"픽업 인증 실패: {exc}", "err")


@app.post("/owner/noshow")
def web_noshow(
    owner_id: int = Form(...),
    order_id: int = Form(...),
    relist: bool = Form(False),
):
    try:
        with get_connection() as conn:
            res = process_noshow_and_relist(conn, owner_id, order_id, relist=relist)
        return _redirect(
            "owner",
            f"노쇼 처리 완료! 주문 #{res['order_id']} → NO_SHOW | 회원 #{res['user_id']} 누적 노쇼 {res['noshow_count']}회 "
            f"(정지={res['is_suspended']}) | 재출품 +{res['relisted_qty']}개",
            "ok",
        )
    except (LastBiteError, psycopg.Error, ValueError) as exc:
        return _redirect("owner", f"노쇼 처리 실패: {exc}", "err")


if __name__ == "__main__":
    import uvicorn

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "60923"))
    uvicorn.run("lastbite.web:app", host=host, port=port, reload=False)

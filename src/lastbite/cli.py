"""LastBite CLI 및 동시성·롤백·인덱스 성능 검증 도구."""

from __future__ import annotations

import threading
from datetime import datetime, timedelta, timezone

import click
import psycopg

from .auction import create_auction_with_tiers, search_open_auctions
from .batch import apply_scheduled_price_drop
from .bid import place_bid_and_issue_pickup
from .db import get_connection
from .errors import LastBiteError
from .order import process_noshow_and_relist, verify_pickup_code
from .report import get_store_waste_savings_report
from .store import register_store


@click.group()
def cli() -> None:
    """LastBite — 마감 임박 식품 역경매 CLI"""


# -----------------------------------------------------------------------------
# store 명령
# -----------------------------------------------------------------------------
@cli.group()
def store() -> None:
    """매장 관리"""


@store.command("create")
@click.option("--owner-id", type=int, required=True)
@click.option("--name", "store_name", required=True)
@click.option("--category", type=click.Choice(["BAKERY", "SIDEDISH", "CAFE", "GROCERY"]), required=True)
@click.option("--district", required=True)
@click.option("--address", required=True)
@click.option("--closing-time", default="21:00")
def cmd_store_create(owner_id, store_name, category, district, address, closing_time):
    try:
        with get_connection() as conn:
            sid = register_store(conn, owner_id, store_name, category, district, address, closing_time)
        click.echo(f"[OK] 매장 등록 완료 (store_id={sid}, name={store_name})")
    except (LastBiteError, psycopg.Error, ValueError) as exc:
        click.echo(f"[ERROR] {exc}", err=True)
        raise SystemExit(1)


# -----------------------------------------------------------------------------
# auction 명령
# -----------------------------------------------------------------------------
@cli.group()
def auction() -> None:
    """역경매 등록 및 검색"""


@auction.command("create")
@click.option("--owner-id", type=int, required=True)
@click.option("--store-id", type=int, required=True)
@click.option("--title", required=True)
@click.option("--weight", "weight_grams", type=int, required=True)
@click.option("--original-price", type=int, required=True)
@click.option("--start-price", type=int, required=True)
@click.option("--qty", "total_qty", type=int, required=True)
@click.option("--deadline", "pickup_deadline", required=True, help="예: 2026-12-18 21:00:00+09")
@click.option("--tiers", required=True, help="형식: step:effective_at:price,step:effective_at:price")
def cmd_auction_create(
    owner_id, store_id, title, weight_grams, original_price, start_price, total_qty, pickup_deadline, tiers
):
    parsed_tiers = []
    for chunk in tiers.split(","):
        parts = chunk.strip().split(":")
        # effective_at may contain ':' (HH:MM), so step is first, price is last, middle joined by ':'
        if len(parts) < 3:
            raise click.BadParameter(f"가격 단계 형식 오류: {chunk}")
        step_no = int(parts[0])
        tier_price = int(parts[-1])
        effective_at = ":".join(parts[1:-1])
        parsed_tiers.append(
            {"step_no": step_no, "effective_at": effective_at, "tier_price": tier_price}
        )

    payload = {
        "title": title,
        "weight_grams": weight_grams,
        "original_price": original_price,
        "start_price": start_price,
        "total_qty": total_qty,
        "pickup_deadline": pickup_deadline,
    }
    try:
        with get_connection() as conn:
            aid = create_auction_with_tiers(conn, owner_id, store_id, payload, parsed_tiers)
        click.echo(
            f"[OK] 역경매 등록 완료 (auction_id={aid}, status=OPEN, remain_qty={total_qty}, "
            f"current_price={start_price}원, 가격 단계 {len(parsed_tiers)}건)"
        )
    except (LastBiteError, psycopg.Error, ValueError) as exc:
        click.echo(f"[ERROR] {exc}", err=True)
        raise SystemExit(1)


@auction.command("search")
@click.option("--district", default=None)
@click.option("--category", default=None)
@click.option("--max-price", type=int, default=None)
@click.option("--limit", type=int, default=20)
@click.option("--offset", type=int, default=0)
def cmd_auction_search(district, category, max_price, limit, offset):
    with get_connection() as conn:
        rows = search_open_auctions(conn, district, category, max_price, limit, offset)
    if not rows:
        click.echo("조건에 맞는 진행 중 역경매가 없습니다.")
        return
    click.echo(f"{'ID':<5} | {'매장명':<14} | {'상품명':<22} | {'현재가':>8} | {'잔여':>4} | 픽업 마감")
    click.echo("-" * 82)
    for r in rows:
        dl = r["pickup_deadline"].strftime("%Y-%m-%d %H:%M")
        click.echo(
            f"{r['auction_id']:<5} | {r['store_name']:<14} | {r['title']:<22} | "
            f"{r['current_price']:>7,}원 | {r['remain_qty']:>4} | {dl}"
        )


# -----------------------------------------------------------------------------
# bid 명령
# -----------------------------------------------------------------------------
@cli.group()
def bid() -> None:
    """즉시 낙찰"""


@bid.command("place")
@click.option("--user-id", type=int, required=True)
@click.option("--auction-id", type=int, required=True)
@click.option("--qty", type=int, default=1)
@click.option("--expected-price", type=int, required=True)
@click.option("--simulate-error", is_flag=True, default=False, help="픽업 코드 단계 강제 오류(ROLLBACK 시연)")
def cmd_bid_place(user_id, auction_id, qty, expected_price, simulate_error):
    try:
        with get_connection(psycopg.IsolationLevel.REPEATABLE_READ) as conn:
            res = place_bid_and_issue_pickup(
                conn, user_id, auction_id, qty, expected_price, simulate_error=simulate_error
            )
        click.echo(
            f"[OK] 낙찰 완료 (order_id={res['order_id']}, unit_price={res['unit_price']}원, "
            f"total_price={res['total_price']}원, pickup_code={res['pickup_code']})"
        )
    except (LastBiteError, psycopg.Error, ValueError) as exc:
        click.echo(f"[ERROR] {exc}", err=True)
        raise SystemExit(1)


# -----------------------------------------------------------------------------
# batch 명령
# -----------------------------------------------------------------------------
@cli.group()
def batch() -> None:
    """자동 가격 인하 배치"""


@batch.command("price-drop")
def cmd_batch_price_drop():
    with get_connection() as conn:
        items = apply_scheduled_price_drop(conn)
    if not items:
        click.echo("[OK] 가격 인하 대상 역경매가 없습니다.")
        return
    for it in items:
        click.echo(
            f"[OK] 가격 인하: auction_id={it['auction_id']} ({it['title']}) "
            f"{it['old_price']:,}원 -> {it['new_price']:,}원"
        )


# -----------------------------------------------------------------------------
# order 명령
# -----------------------------------------------------------------------------
@cli.group()
def order() -> None:
    """픽업 인증 및 노쇼 처리"""


@order.command("verify")
@click.option("--owner-id", type=int, required=True)
@click.option("--code", "code_value", required=True)
def cmd_order_verify(owner_id, code_value):
    try:
        with get_connection() as conn:
            res = verify_pickup_code(conn, owner_id, code_value)
        click.echo(
            f"[OK] 픽업 인증 완료 (order_id={res['order_id']}, code={res['code_value']}, verified_at={res['verified_at']})"
        )
    except (LastBiteError, psycopg.Error, ValueError) as exc:
        click.echo(f"[ERROR] {exc}", err=True)
        raise SystemExit(1)


@order.command("noshow")
@click.option("--owner-id", type=int, required=True)
@click.option("--order-id", type=int, required=True)
@click.option("--reason", default="픽업 마감 시각 초과 미수령")
@click.option("--relist", is_flag=True, default=False)
def cmd_order_noshow(owner_id, order_id, reason, relist):
    try:
        with get_connection() as conn:
            res = process_noshow_and_relist(conn, owner_id, order_id, reason=reason, relist=relist)
        click.echo(
            f"[OK] 노쇼 처리 완료 (order_id={res['order_id']} -> NO_SHOW, "
            f"user_id={res['user_id']} 누적 노쇼 {res['noshow_count']}회, "
            f"계정정지={res['is_suspended']}, 재출품 복구 수량=+{res['relisted_qty']})"
        )
    except (LastBiteError, psycopg.Error, ValueError) as exc:
        click.echo(f"[ERROR] {exc}", err=True)
        raise SystemExit(1)


# -----------------------------------------------------------------------------
# report 명령
# -----------------------------------------------------------------------------
@cli.group()
def report() -> None:
    """폐기 절감량 및 낙찰 통계"""


@report.command("savings")
@click.option("--days", type=int, default=30)
@click.option("--district", default=None)
def cmd_report_savings(days, district):
    end_dt = datetime.now(timezone.utc) + timedelta(days=1)
    start_dt = end_dt - timedelta(days=days + 1)
    with get_connection() as conn:
        rows = get_store_waste_savings_report(conn, start_dt.isoformat(), end_dt.isoformat(), district)
    click.echo(f"{'매장명':<14} | {'지역':<6} | {'수령건수':>6} | {'절감중량(kg)':>10} | {'매출액':>10} | {'노쇼율':>6}")
    click.echo("-" * 74)
    for r in rows:
        click.echo(
            f"{r['store_name']:<14} | {r['district']:<6} | {r['picked_up_orders']:>6} | "
            f"{float(r['saved_kg']):>9.2f}kg | {int(r['total_sales']):>9,}원 | {float(r['noshow_rate_pct']):>5.1f}%"
        )


# -----------------------------------------------------------------------------
# test 명령 (시연용 동시성 · 가격 충돌 · 인덱스 EXPLAIN 비교)
# -----------------------------------------------------------------------------
@cli.group()
def test() -> None:
    """동시성 · 롤백 · 인덱스 성능 검증 시연 도구"""


@test.command("concurrent-bid")
@click.option("--auction-id", type=int, required=True)
@click.option("--users", required=True, help="쉼표 구분 user_id 목록 (예: 6,7)")
@click.option("--expected-price", type=int, required=True)
@click.option("--qty", type=int, default=1)
def cmd_test_concurrent_bid(auction_id, users, expected_price, qty):
    """TEST-03: 동일 역경매에 다수 세션 동시 낙찰 경합 검증."""
    user_ids = [int(u.strip()) for u in users.split(",") if u.strip()]
    barrier = threading.Barrier(len(user_ids))
    results: list[str] = []
    lock = threading.Lock()

    def worker(uid: int) -> None:
        try:
            with get_connection(psycopg.IsolationLevel.REPEATABLE_READ) as conn:
                barrier.wait(timeout=5)
                res = place_bid_and_issue_pickup(conn, uid, auction_id, qty, expected_price)
                msg = (
                    f"[Session user_id={uid}] [OK] 낙찰 완료 "
                    f"(order_id={res['order_id']}, pickup_code={res['pickup_code']})"
                )
        except Exception as exc:
            msg = f"[Session user_id={uid}] [FAIL] 낙찰 실패: {exc}"
        with lock:
            results.append(msg)

    threads = [threading.Thread(target=worker, args=(uid,)) for uid in user_ids]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    for line in results:
        click.echo(line)

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT auction_id, remain_qty, status FROM auctions WHERE auction_id = %s;",
                (auction_id,),
            )
            a = cur.fetchone()
    click.echo(f"[DB 검증] auction_id={a['auction_id']}, remain_qty={a['remain_qty']}, status={a['status']}")


@test.command("price-race")
@click.option("--auction-id", type=int, default=103)
@click.option("--user-id", type=int, default=5)
@click.option("--expected-price", type=int, default=10000)
def cmd_test_price_race(auction_id, user_id, expected_price):
    """TEST-04: 자동 가격 인하 배치와 소비자 낙찰 동시 경합 검증."""
    barrier = threading.Barrier(2)
    logs: list[str] = []
    lock = threading.Lock()

    def run_batch():
        with get_connection() as conn:
            barrier.wait(timeout=5)
            items = apply_scheduled_price_drop(conn)
            with lock:
                logs.append(f"[Batch] 가격 인하 반영 건수: {len(items)} ({items})")

    def run_bid():
        try:
            with get_connection(psycopg.IsolationLevel.REPEATABLE_READ) as conn:
                barrier.wait(timeout=5)
                res = place_bid_and_issue_pickup(conn, user_id, auction_id, 1, expected_price)
                with lock:
                    logs.append(f"[Bid user_id={user_id}] [OK] 단가 {res['unit_price']}원 낙찰 (order_id={res['order_id']})")
        except Exception as exc:
            with lock:
                logs.append(f"[Bid user_id={user_id}] [SAFE ROLLBACK] {exc}")

    t1 = threading.Thread(target=run_batch)
    t2 = threading.Thread(target=run_bid)
    t1.start()
    t2.start()
    t1.join()
    t2.join()

    for line in logs:
        click.echo(line)


@test.command("explain-index")
def cmd_test_explain_index():
    """TEST-06: 복합 검색(QRY-05) 인덱스 적용 전후 EXPLAIN ANALYZE 비교."""
    explain_sql = """
        EXPLAIN (ANALYZE, BUFFERS)
        SELECT a.auction_id, s.store_name, a.title, a.current_price, a.remain_qty
        FROM auctions a
        JOIN stores s ON a.store_id = s.store_id
        WHERE a.status = 'OPEN'
          AND a.remain_qty > 0
          AND s.district = %s
          AND s.category = %s
          AND a.current_price <= %s
        ORDER BY a.current_price ASC, a.pickup_deadline ASC
        LIMIT 20 OFFSET 0;
    """
    with get_connection() as conn:
        with conn.cursor() as cur:
            click.echo("=== [1] 인덱스 적용 상태 (WITH INDEX) ===")
            cur.execute(explain_sql, ("마포구", "BAKERY", 10000))
            for r in cur.fetchall():
                click.echo(r["QUERY PLAN"])

            click.echo("\n=== [2] 인덱스 제거 상태 (WITHOUT INDEX — 롤백으로 원복됨) ===")
            cur.execute("DROP INDEX IF EXISTS idx_auctions_open_price;")
            cur.execute("DROP INDEX IF EXISTS idx_stores_district_category;")
            cur.execute(explain_sql, ("마포구", "BAKERY", 10000))
            for r in cur.fetchall():
                click.echo(r["QUERY PLAN"])
        # 트랜잭션 롤백하여 인덱스를 원상 복구
        conn.rollback()
        click.echo("\n[OK] 테스트용 DROP INDEX는 ROLLBACK되어 인덱스가 그대로 유지됩니다.")

"""픽업 수령 인증 및 노쇼 패널티·재출품 처리 (FEAT-06, FEAT-07 / FUNC-06, FUNC-07 / QRY-13~18)."""

from __future__ import annotations

from datetime import datetime, timezone

import psycopg

from .errors import (
    InvalidOrderStateError,
    InvalidPickupCodeError,
    PermissionDeniedError,
)


def verify_pickup_code(
    conn: psycopg.Connection,
    owner_id: int,
    code_value: str,
) -> dict:
    """FUNC-06: 1회용 픽업 코드 잠금 검증 및 수령 완료 전환 (QRY-13, QRY-14)."""
    code = code_value.strip().upper()
    try:
        with conn.cursor() as cur:
            # QRY-13: 4-way JOIN + FOR UPDATE OF pc, o (동시 중복 인증 차단)
            cur.execute(
                """
                SELECT
                    pc.pickup_code_id,
                    pc.order_id,
                    pc.expires_at,
                    pc.verified_at,
                    o.order_status,
                    s.owner_id
                FROM pickup_codes pc
                JOIN orders o   ON o.order_id = pc.order_id
                JOIN auctions a ON a.auction_id = o.auction_id
                JOIN stores s   ON s.store_id = a.store_id
                WHERE pc.code_value = %s
                FOR UPDATE OF pc, o;
                """,
                (code,),
            )
            row = cur.fetchone()
            if row is None:
                raise InvalidPickupCodeError(f"존재하지 않는 픽업 코드입니다 ({code}).")
            if int(row["owner_id"]) != int(owner_id):
                raise PermissionDeniedError("본인 매장의 주문 픽업 코드만 인증할 수 있습니다.")
            if row["verified_at"] is not None:
                raise InvalidPickupCodeError("이미 사용된 픽업 코드입니다.")
            if row["order_status"] != "CONFIRMED":
                raise InvalidOrderStateError(
                    f"수령 가능한 주문 상태가 아닙니다 (현재 상태: {row['order_status']})."
                )
            if row["expires_at"] < datetime.now(timezone.utc):
                raise InvalidPickupCodeError("만료된 픽업 코드입니다.")

            # QRY-14: Writable CTE로 코드 사용 처리 및 주문 PICKED_UP 원자적 갱신
            cur.execute(
                """
                WITH mark_code AS (
                    UPDATE pickup_codes
                    SET verified_at = NOW()
                    WHERE pickup_code_id = %s
                      AND verified_at IS NULL
                    RETURNING order_id, verified_at
                )
                UPDATE orders
                SET order_status = 'PICKED_UP'
                FROM mark_code
                WHERE orders.order_id = mark_code.order_id
                  AND orders.order_status = 'CONFIRMED'
                RETURNING orders.order_id, mark_code.verified_at;
                """,
                (row["pickup_code_id"],),
            )
            updated = cur.fetchone()
            if updated is None:
                raise InvalidPickupCodeError("픽업 인증 처리에 실패했습니다.")

        conn.commit()
        return {
            "order_id": int(updated["order_id"]),
            "code_value": code,
            "verified_at": updated["verified_at"].isoformat(),
        }
    except Exception:
        conn.rollback()
        raise


def process_noshow_and_relist(
    conn: psycopg.Connection,
    owner_id: int,
    order_id: int,
    reason: str = "픽업 마감 시각 초과 미수령",
    relist: bool = False,
) -> dict:
    """FUNC-07: 고정 잠금 순서(orders → users → auctions)로 노쇼 패널티 및 재출품 처리 (QRY-15~18)."""
    try:
        with conn.cursor() as cur:
            # QRY-15: 잠금 1단계 — orders 행 잠금 조회
            cur.execute(
                """
                SELECT
                    o.order_id,
                    o.user_id,
                    o.auction_id,
                    o.quantity,
                    o.order_status,
                    a.pickup_deadline,
                    s.owner_id
                FROM orders o
                JOIN auctions a ON a.auction_id = o.auction_id
                JOIN stores s   ON s.store_id = a.store_id
                WHERE o.order_id = %s
                FOR UPDATE OF o;
                """,
                (order_id,),
            )
            order = cur.fetchone()
            if order is None:
                raise ValueError(f"존재하지 않는 주문입니다 (order_id={order_id}).")
            if int(order["owner_id"]) != int(owner_id):
                raise PermissionDeniedError("본인 매장의 주문만 노쇼 처리할 수 있습니다.")
            if order["order_status"] != "CONFIRMED":
                raise InvalidOrderStateError(
                    f"CONFIRMED 상태의 주문만 노쇼 처리할 수 있습니다 (현재: {order['order_status']})."
                )

            # QRY-16: 주문 NO_SHOW 전환 및 noshow_penalties 기록 (Writable CTE)
            cur.execute(
                """
                WITH upd AS (
                    UPDATE orders
                    SET order_status = 'NO_SHOW'
                    WHERE order_id = %s
                      AND order_status = 'CONFIRMED'
                    RETURNING order_id, user_id
                )
                INSERT INTO noshow_penalties (user_id, order_id, reason)
                SELECT user_id, order_id, %s
                FROM upd
                RETURNING penalty_id;
                """,
                (order_id, reason),
            )
            penalty = cur.fetchone()
            if penalty is None:
                raise InvalidOrderStateError("노쇼 패널티 기록에 실패했습니다.")

            # QRY-17: 잠금 2단계 — users 행 갱신 (누적 노쇼 +1, 3회 도달 시 자동 정지)
            cur.execute(
                """
                UPDATE users
                SET noshow_count = noshow_count + 1,
                    is_suspended = CASE
                        WHEN noshow_count + 1 >= 3 THEN TRUE
                        ELSE is_suspended
                    END
                WHERE user_id = %s
                RETURNING noshow_count, is_suspended;
                """,
                (order["user_id"],),
            )
            user_state = cur.fetchone()

            relisted_qty = 0
            if relist:
                # QRY-18: 잠금 3단계 — 마감 전 물량에 한해 auctions 재고 복구
                cur.execute(
                    """
                    UPDATE auctions
                    SET remain_qty = remain_qty + %s,
                        status = CASE WHEN status = 'SOLD_OUT' THEN 'OPEN' ELSE status END,
                        updated_at = NOW()
                    WHERE auction_id = %s
                      AND pickup_deadline > NOW()
                      AND remain_qty + %s <= total_qty;
                    """,
                    (order["quantity"], order["auction_id"], order["quantity"]),
                )
                if cur.rowcount == 1:
                    relisted_qty = int(order["quantity"])

        conn.commit()
        return {
            "order_id": int(order["order_id"]),
            "penalty_id": int(penalty["penalty_id"]),
            "user_id": int(order["user_id"]),
            "noshow_count": int(user_state["noshow_count"]),
            "is_suspended": bool(user_state["is_suspended"]),
            "relisted_qty": relisted_qty,
        }
    except Exception:
        conn.rollback()
        raise

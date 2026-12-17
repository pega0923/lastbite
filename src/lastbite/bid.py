"""현재가 즉시 낙찰 및 1회용 픽업 코드 발급 (FEAT-04 / FUNC-04 / QRY-06~10)."""

from __future__ import annotations

import secrets
import string

import psycopg

from .errors import (
    ConcurrencyConflictError,
    OutOfStockError,
    PriceChangedError,
    SimulatedFailureError,
    SuspendedUserError,
)

_CODE_ALPHABET = string.ascii_uppercase + string.digits


def _generate_pickup_code() -> str:
    return "LB" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(6))


def place_bid_and_issue_pickup(
    conn: psycopg.Connection,
    user_id: int,
    auction_id: int,
    qty: int,
    expected_price: int,
    simulate_error: bool = False,
) -> dict:
    """FUNC-04: REPEATABLE READ + FOR UPDATE 기반 원자적 즉시 낙찰 (QRY-06 ~ QRY-10)."""
    if qty <= 0:
        raise ValueError("낙찰 수량은 1 이상이어야 합니다.")

    # REPEATABLE READ 격리 수준 설정 (Non-Repeatable Read 및 동시 갱신 충돌 차단)
    if conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE:
        conn.isolation_level = psycopg.IsolationLevel.REPEATABLE_READ

    try:
        with conn.cursor() as cur:
            # QRY-06: 소비자 이용 정지 여부 조회
            cur.execute(
                "SELECT is_suspended, noshow_count FROM users WHERE user_id = %s;",
                (user_id,),
            )
            user = cur.fetchone()
            if user is None:
                raise ValueError(f"존재하지 않는 회원입니다 (user_id={user_id}).")
            if user["is_suspended"]:
                raise SuspendedUserError(
                    f"누적 노쇼({user['noshow_count']}회)로 이용이 정지된 계정입니다."
                )

            # QRY-07: 역경매 상품 행 배타 잠금 조회 (FOR UPDATE)
            cur.execute(
                """
                SELECT current_price, remain_qty, status, pickup_deadline
                FROM auctions
                WHERE auction_id = %s
                FOR UPDATE;
                """,
                (auction_id,),
            )
            auction = cur.fetchone()
            if auction is None:
                raise ValueError(f"존재하지 않는 역경매 상품입니다 (auction_id={auction_id}).")

            if auction["status"] != "OPEN" or auction["remain_qty"] < qty:
                raise OutOfStockError(
                    f"잔여 수량이 부족하여 매진되었습니다 (상태={auction['status']}, 잔여={auction['remain_qty']})."
                )

            current_price = int(auction["current_price"])
            if current_price != int(expected_price):
                raise PriceChangedError(
                    f"현재가가 변동되었습니다 (요청={expected_price}원, 현재={current_price}원). 가격을 다시 확인해 주세요."
                )

            # QRY-08: 조건부 재고 차감 및 매진 상태 전환 (갱신 손실 이중 방어)
            cur.execute(
                """
                UPDATE auctions
                SET remain_qty = remain_qty - %s,
                    status = CASE WHEN remain_qty - %s = 0 THEN 'SOLD_OUT' ELSE status END,
                    updated_at = NOW()
                WHERE auction_id = %s
                  AND status = 'OPEN'
                  AND remain_qty >= %s;
                """,
                (qty, qty, auction_id, qty),
            )
            if cur.rowcount != 1:
                raise OutOfStockError("동시 요청으로 인해 잔여 수량이 소진되었습니다.")

            total_price = qty * current_price

            # QRY-09: 낙찰 주문 생성 (단가 스냅샷 보존)
            cur.execute(
                """
                INSERT INTO orders (auction_id, user_id, quantity, unit_price, total_price, order_status)
                VALUES (%s, %s, %s, %s, %s, 'CONFIRMED')
                RETURNING order_id;
                """,
                (auction_id, user_id, qty, current_price, total_price),
            )
            order_id = int(cur.fetchone()["order_id"])

            # SC-04 / TEST-05: 재고 차감·주문 생성 이후 강제 장애 유발 → 전체 롤백 검증
            if simulate_error:
                raise SimulatedFailureError(
                    "픽업 코드 생성 중 강제 오류가 발생하여 전체 거래가 취소(ROLLBACK)되었습니다."
                )

            # QRY-10: 1회용 픽업 인증 코드 발급
            pickup_code = _generate_pickup_code()
            cur.execute(
                """
                INSERT INTO pickup_codes (order_id, code_value, expires_at)
                VALUES (%s, %s, %s);
                """,
                (order_id, pickup_code, auction["pickup_deadline"]),
            )

        conn.commit()
        return {
            "order_id": order_id,
            "auction_id": auction_id,
            "user_id": user_id,
            "quantity": qty,
            "unit_price": current_price,
            "total_price": total_price,
            "pickup_code": pickup_code,
        }
    except psycopg.errors.SerializationFailure as exc:
        conn.rollback()
        raise ConcurrencyConflictError(
            "동시 낙찰 경합으로 인해 트랜잭션이 충돌하여 롤백되었습니다. 다시 시도해 주세요."
        ) from exc
    except Exception:
        conn.rollback()
        raise

"""역경매 상품 등록 및 복합 조건 검색 (FEAT-02, FEAT-03 / FUNC-02, FUNC-03 / QRY-03~05)."""

from __future__ import annotations

import psycopg

from .errors import PermissionDeniedError


def create_auction_with_tiers(
    conn: psycopg.Connection,
    owner_id: int,
    store_id: int,
    payload: dict,
    tiers: list[dict],
) -> int:
    """FUNC-02: 단일 트랜잭션으로 역경매 상품과 할인 가격 단계를 일괄 등록 (QRY-03, QRY-04)."""
    if not tiers:
        raise ValueError("최소 1개 이상의 할인 가격 단계(price_tiers)가 필요합니다.")

    try:
        with conn.cursor() as cur:
            # QRY-03: 매장 소유권 동시 검증 및 역경매 상품 등록
            cur.execute(
                """
                INSERT INTO auctions (
                    store_id, title, weight_grams, original_price, current_price,
                    total_qty, remain_qty, status, pickup_deadline
                )
                SELECT
                    s.store_id, %s, %s, %s, %s, %s, %s, 'OPEN', %s
                FROM stores s
                WHERE s.store_id = %s AND s.owner_id = %s
                RETURNING auction_id;
                """,
                (
                    payload["title"],
                    int(payload["weight_grams"]),
                    int(payload["original_price"]),
                    int(payload["start_price"]),
                    int(payload["total_qty"]),
                    int(payload["total_qty"]),
                    payload["pickup_deadline"],
                    store_id,
                    owner_id,
                ),
            )
            row = cur.fetchone()
            if row is None:
                raise PermissionDeniedError(
                    f"매장(store_id={store_id})이 존재하지 않거나 점주(owner_id={owner_id}) 소유가 아닙니다."
                )
            auction_id = int(row["auction_id"])

            # QRY-04: 시간대별 할인 가격 단계 일괄 삽입
            for t in tiers:
                cur.execute(
                    """
                    INSERT INTO price_tiers (auction_id, step_no, effective_at, tier_price)
                    VALUES (%s, %s, %s, %s);
                    """,
                    (
                        auction_id,
                        int(t["step_no"]),
                        t["effective_at"],
                        int(t["tier_price"]),
                    ),
                )
        conn.commit()
        return auction_id
    except Exception:
        conn.rollback()
        raise


def search_open_auctions(
    conn: psycopg.Connection,
    district: str | None = None,
    category: str | None = None,
    max_price: int | None = None,
    limit: int = 20,
    offset: int = 0,
) -> list[dict]:
    """FUNC-03: 지역·업종·최대가격 복합 조건 검색 및 정렬·페이지네이션 (QRY-05)."""
    district_param = district.strip() if district and district.strip() else None
    category_param = category.strip().upper() if category and category.strip() else None

    with conn.cursor() as cur:
        # QRY-05: 복합 조건 검색 (idx_stores_district_category, idx_auctions_open_price 활용)
        cur.execute(
            """
            SELECT
                a.auction_id,
                s.store_id,
                s.store_name,
                s.category,
                s.district,
                a.title,
                a.weight_grams,
                a.original_price,
                a.current_price,
                a.total_qty,
                a.remain_qty,
                a.status,
                a.pickup_deadline
            FROM auctions a
            JOIN stores s ON a.store_id = s.store_id
            WHERE a.status = 'OPEN'
              AND a.remain_qty > 0
              AND (%s::text IS NULL OR s.district = %s)
              AND (%s::text IS NULL OR s.category = %s)
              AND (%s::int  IS NULL OR a.current_price <= %s)
            ORDER BY a.current_price ASC, a.pickup_deadline ASC
            LIMIT %s OFFSET %s;
            """,
            (
                district_param,
                district_param,
                category_param,
                category_param,
                max_price,
                max_price,
                limit,
                offset,
            ),
        )
        return list(cur.fetchall())

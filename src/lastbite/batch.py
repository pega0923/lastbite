"""시간대별 자동 가격 인하 배치 (FEAT-05 / FUNC-05 / QRY-11, QRY-12)."""

from __future__ import annotations

from datetime import datetime, timezone

import psycopg


def apply_scheduled_price_drop(
    conn: psycopg.Connection,
    now_ts: str | None = None,
) -> list[dict]:
    """FUNC-05: 적용 시각이 도래한 가격 단계를 SKIP LOCKED로 안전하게 반영 (QRY-11, QRY-12)."""
    target_ts = now_ts or datetime.now(timezone.utc).isoformat()
    updated_items: list[dict] = []

    try:
        with conn.cursor() as cur:
            # QRY-11: 가격 인하 대상 역경매 잠금 조회 (낙찰 중인 행은 SKIP LOCKED로 교착 회피)
            cur.execute(
                """
                SELECT
                    a.auction_id,
                    t.tier_price,
                    a.current_price AS old_price,
                    a.title
                FROM auctions a
                JOIN (
                    SELECT DISTINCT ON (auction_id)
                        auction_id,
                        tier_price
                    FROM price_tiers
                    WHERE effective_at <= %s
                    ORDER BY auction_id, effective_at DESC
                ) t ON t.auction_id = a.auction_id
                WHERE a.status = 'OPEN'
                  AND t.tier_price < a.current_price
                FOR UPDATE OF a SKIP LOCKED;
                """,
                (target_ts,),
            )
            candidates = list(cur.fetchall())

            # QRY-12: 역경매 현재가 일괄 인하
            for row in candidates:
                cur.execute(
                    """
                    UPDATE auctions
                    SET current_price = %s,
                        updated_at = NOW()
                    WHERE auction_id = %s
                      AND status = 'OPEN'
                      AND current_price > %s;
                    """,
                    (row["tier_price"], row["auction_id"], row["tier_price"]),
                )
                if cur.rowcount == 1:
                    updated_items.append(
                        {
                            "auction_id": int(row["auction_id"]),
                            "title": row["title"],
                            "old_price": int(row["old_price"]),
                            "new_price": int(row["tier_price"]),
                        }
                    )
        conn.commit()
        return updated_items
    except Exception:
        conn.rollback()
        raise

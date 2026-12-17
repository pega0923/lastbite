"""매장별 폐기 식품 절감량 및 낙찰 통계 보고서 (FEAT-08 / FUNC-08 / QRY-19)."""

from __future__ import annotations

import psycopg


def get_store_waste_savings_report(
    conn: psycopg.Connection,
    start_date: str,
    end_date: str,
    district: str | None = None,
) -> list[dict]:
    """FUNC-08: CTE + LEFT JOIN + FILTER 집계로 기간별 매장 통계 산출 (QRY-19)."""
    district_param = district.strip() if district and district.strip() else None

    with conn.cursor() as cur:
        # QRY-19: 매장별 폐기 식품 절감량(kg), 매출, 노쇼율 통계
        cur.execute(
            """
            WITH period_orders AS (
                SELECT
                    a.store_id,
                    o.order_status,
                    o.quantity,
                    o.total_price,
                    a.weight_grams,
                    a.original_price,
                    o.unit_price
                FROM orders o
                JOIN auctions a ON a.auction_id = o.auction_id
                WHERE o.ordered_at >= %s::timestamptz
                  AND o.ordered_at <  %s::timestamptz
            )
            SELECT
                s.store_id,
                s.store_name,
                s.category,
                s.district,
                COUNT(*) FILTER (WHERE po.order_status = 'PICKED_UP') AS picked_up_orders,
                COALESCE(
                    ROUND(
                        SUM(po.quantity * po.weight_grams) FILTER (WHERE po.order_status = 'PICKED_UP') / 1000.0,
                        2
                    ),
                    0
                ) AS saved_kg,
                COALESCE(
                    SUM(po.total_price) FILTER (WHERE po.order_status = 'PICKED_UP'),
                    0
                ) AS total_sales,
                COALESCE(
                    ROUND(
                        100.0 * COUNT(*) FILTER (WHERE po.order_status = 'NO_SHOW') / NULLIF(COUNT(po.store_id), 0),
                        1
                    ),
                    0
                ) AS noshow_rate_pct
            FROM stores s
            LEFT JOIN period_orders po ON po.store_id = s.store_id
            WHERE (%s::text IS NULL OR s.district = %s)
            GROUP BY s.store_id, s.store_name, s.category, s.district
            ORDER BY saved_kg DESC, total_sales DESC;
            """,
            (start_date, end_date, district_param, district_param),
        )
        return list(cur.fetchall())

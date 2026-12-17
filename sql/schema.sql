-- =============================================================================
-- LastBite (네덜란드식 역경매 기반 마감 임박 식품 떨이 플랫폼)
-- PostgreSQL 16 스키마 정의서 (3NF 정규화)
-- 팀명: 네온
-- 실행 예시: psql -h 127.0.0.1 -p 15433 -U pega0923 -d pega0923 -f sql/schema.sql
-- =============================================================================

BEGIN;

-- 재현 가능한 초기화를 위해 의존 역순으로 기존 테이블 제거
DROP TABLE IF EXISTS noshow_penalties CASCADE;
DROP TABLE IF EXISTS pickup_codes CASCADE;
DROP TABLE IF EXISTS orders CASCADE;
DROP TABLE IF EXISTS price_tiers CASCADE;
DROP TABLE IF EXISTS auctions CASCADE;
DROP TABLE IF EXISTS stores CASCADE;
DROP TABLE IF EXISTS users CASCADE;

-- 1. users: 회원 (소비자 / 점주 / 관리자)
CREATE TABLE users (
    user_id        BIGSERIAL    PRIMARY KEY,
    email          VARCHAR(120) NOT NULL UNIQUE,
    password_hash  VARCHAR(255) NOT NULL,
    name           VARCHAR(60)  NOT NULL,
    phone          VARCHAR(20)  NOT NULL UNIQUE,
    role           VARCHAR(15)  NOT NULL
                   CHECK (role IN ('CUSTOMER', 'OWNER', 'ADMIN')),
    noshow_count   INT          NOT NULL DEFAULT 0
                   CHECK (noshow_count >= 0),
    is_suspended   BOOLEAN      NOT NULL DEFAULT FALSE,
    created_at     TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- 2. stores: 입점 매장 (베이커리 · 반찬가게 · 카페 · 식료품)
CREATE TABLE stores (
    store_id      BIGSERIAL    PRIMARY KEY,
    owner_id      BIGINT       NOT NULL
                  REFERENCES users(user_id) ON DELETE RESTRICT,
    store_name    VARCHAR(100) NOT NULL,
    category      VARCHAR(30)  NOT NULL
                  CHECK (category IN ('BAKERY', 'SIDEDISH', 'CAFE', 'GROCERY')),
    district      VARCHAR(50)  NOT NULL,
    address       VARCHAR(200) NOT NULL,
    closing_time  TIME         NOT NULL,
    created_at    TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- 3. auctions: 마감 임박 역경매 상품
CREATE TABLE auctions (
    auction_id      BIGSERIAL    PRIMARY KEY,
    store_id        BIGINT       NOT NULL
                    REFERENCES stores(store_id) ON DELETE RESTRICT,
    title           VARCHAR(120) NOT NULL,
    weight_grams    INT          NOT NULL CHECK (weight_grams > 0),
    original_price  INT          NOT NULL CHECK (original_price > 0),
    current_price   INT          NOT NULL
                    CHECK (current_price > 0 AND current_price <= original_price),
    total_qty       INT          NOT NULL CHECK (total_qty > 0),
    remain_qty      INT          NOT NULL
                    CHECK (remain_qty >= 0 AND remain_qty <= total_qty),
    status          VARCHAR(15)  NOT NULL DEFAULT 'OPEN'
                    CHECK (status IN ('OPEN', 'SOLD_OUT', 'CLOSED', 'CANCELLED')),
    pickup_deadline TIMESTAMPTZ  NOT NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- 4. price_tiers: 역경매 시간대별 자동 할인 가격 단계
CREATE TABLE price_tiers (
    tier_id       BIGSERIAL   PRIMARY KEY,
    auction_id    BIGINT      NOT NULL
                  REFERENCES auctions(auction_id) ON DELETE CASCADE,
    step_no       INT         NOT NULL CHECK (step_no >= 1),
    effective_at  TIMESTAMPTZ NOT NULL,
    tier_price    INT         NOT NULL CHECK (tier_price > 0),
    CONSTRAINT uq_price_tiers_auction_step      UNIQUE (auction_id, step_no),
    CONSTRAINT uq_price_tiers_auction_effective UNIQUE (auction_id, effective_at)
);

-- 5. orders: 역경매 낙찰 주문 (단가 스냅샷 보존)
CREATE TABLE orders (
    order_id      BIGSERIAL   PRIMARY KEY,
    auction_id    BIGINT      NOT NULL
                  REFERENCES auctions(auction_id) ON DELETE RESTRICT,
    user_id       BIGINT      NOT NULL
                  REFERENCES users(user_id) ON DELETE RESTRICT,
    quantity      INT         NOT NULL CHECK (quantity > 0),
    unit_price    INT         NOT NULL CHECK (unit_price > 0),
    total_price   INT         NOT NULL CHECK (total_price = quantity * unit_price),
    order_status  VARCHAR(15) NOT NULL DEFAULT 'CONFIRMED'
                  CHECK (order_status IN ('CONFIRMED', 'PICKED_UP', 'NO_SHOW', 'CANCELLED')),
    ordered_at    TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 6. pickup_codes: 주문별 1회용 픽업 인증 코드 (orders와 1:1)
CREATE TABLE pickup_codes (
    pickup_code_id  BIGSERIAL   PRIMARY KEY,
    order_id        BIGINT      NOT NULL UNIQUE
                    REFERENCES orders(order_id) ON DELETE CASCADE,
    code_value      CHAR(8)     NOT NULL UNIQUE,
    expires_at      TIMESTAMPTZ NOT NULL,
    verified_at     TIMESTAMPTZ NULL
);

-- 7. noshow_penalties: 노쇼 위반 패널티 이력
CREATE TABLE noshow_penalties (
    penalty_id  BIGSERIAL    PRIMARY KEY,
    user_id     BIGINT       NOT NULL
                REFERENCES users(user_id) ON DELETE RESTRICT,
    order_id    BIGINT       NOT NULL UNIQUE
                REFERENCES orders(order_id) ON DELETE RESTRICT,
    reason      VARCHAR(100) NOT NULL,
    created_at  TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

-- =============================================================================
-- 인덱스 설계 (복합 조건 검색, 가격 인하 배치, 통계 집계 성능 최적화)
-- =============================================================================

-- QRY-05, QRY-19: 지역·업종 복합 조건 검색 및 통계 필터링
CREATE INDEX idx_stores_district_category
    ON stores (district, category);

-- QRY-05: 진행 중(OPEN) 역경매의 최대가 필터 및 가격 오름차순 정렬
CREATE INDEX idx_auctions_open_price
    ON auctions (status, current_price, pickup_deadline);

-- QRY-11: 적용 시각이 도래한 가격 단계 빠른 탐색
CREATE INDEX idx_price_tiers_effective
    ON price_tiers (effective_at, auction_id);

-- QRY-19: 회원별 주문 이력 및 기간별 낙찰·폐기 절감 집계
CREATE INDEX idx_orders_user_status_time
    ON orders (user_id, order_status, ordered_at DESC);

-- QRY-15, QRY-19: 역경매별 확정·수령·노쇼 주문 집계
CREATE INDEX idx_orders_auction_status
    ON orders (auction_id, order_status);

COMMIT;

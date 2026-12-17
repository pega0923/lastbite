-- =============================================================================
-- LastBite 초기 시드 데이터 (시연용 기본 데이터 + 성능 검증용 1,500+ 이력 데이터)
-- 실행 예시: psql -h 127.0.0.1 -p 15433 -U pega0923 -d pega0923 -f sql/seed.sql
-- 참고: 모든 시연 계정 기본 비밀번호는 'pass1234!' (bcrypt 해시 저장)
-- =============================================================================

BEGIN;

TRUNCATE TABLE noshow_penalties, pickup_codes, orders, price_tiers, auctions, stores, users
RESTART IDENTITY CASCADE;

-- -----------------------------------------------------------------------------
-- 1. 시연용 회원 (users)
-- -----------------------------------------------------------------------------
INSERT INTO users (user_id, email, password_hash, name, phone, role, noshow_count, is_suspended) VALUES
(1,  'admin@lastbite.kr',    '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '시스템관리자', '010-0000-0001', 'ADMIN',    0, FALSE),
(2,  'owner1@lastbite.kr',   '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '김제빵',       '010-1111-0002', 'OWNER',    0, FALSE),
(3,  'owner2@lastbite.kr',   '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '이반찬',       '010-1111-0003', 'OWNER',    0, FALSE),
(4,  'owner3@lastbite.kr',   '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '박카페',       '010-1111-0004', 'OWNER',    0, FALSE),
(5,  'cust1@lastbite.kr',    '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '최민지',       '010-2222-0005', 'CUSTOMER', 0, FALSE),
(6,  'cust2@lastbite.kr',    '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '정우성',       '010-2222-0006', 'CUSTOMER', 0, FALSE),
(7,  'cust3@lastbite.kr',    '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '한서연',       '010-2222-0007', 'CUSTOMER', 0, FALSE),
(8,  'cust4@lastbite.kr',    '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '오지훈',       '010-2222-0008', 'CUSTOMER', 0, FALSE),
(9,  'cust_warn@lastbite.kr','$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '윤노쇼',       '010-2222-0009', 'CUSTOMER', 2, FALSE),
(10, 'cust_ban@lastbite.kr', '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2', '강정지',       '010-2222-0010', 'CUSTOMER', 3, TRUE);

-- 성능 검증용 추가 일반 소비자 40명 (user_id 11 ~ 50)
INSERT INTO users (user_id, email, password_hash, name, phone, role, noshow_count, is_suspended)
SELECT
    g,
    'bulk_user_' || g || '@lastbite.kr',
    '$2b$12$8K1p/a0dL1LXMIgoEDFrwOfMQbT8k1m7R6m4Y2rJ5e8k1m7R6m4Y2',
    '테스트회원' || g,
    '010-9000-' || LPAD(g::text, 4, '0'),
    'CUSTOMER',
    0,
    FALSE
FROM generate_series(11, 50) AS g;

-- -----------------------------------------------------------------------------
-- 2. 시연용 입점 매장 (stores)
-- -----------------------------------------------------------------------------
INSERT INTO stores (store_id, owner_id, store_name, category, district, address, closing_time) VALUES
(10, 2, '망원버터하우스',   'BAKERY',   '마포구',   '서울 마포구 포은로 82 1층',       '21:00'),
(11, 3, '연남집반찬',       'SIDEDISH', '마포구',   '서울 마포구 동교로 245 1층',      '20:30'),
(12, 4, '신촌로스터즈',     'CAFE',     '서대문구', '서울 서대문구 연세로 55 1층',     '22:00'),
(13, 2, '역삼프레시마켓',   'GROCERY',  '강남구',   '서울 강남구 테헤란로 142 지하1층', '21:30'),
(14, 3, '성수사워도우랩',   'BAKERY',   '성동구',   '서울 성동구 연무장길 31 1층',     '20:00');

-- -----------------------------------------------------------------------------
-- 3. 시연용 진행 중 역경매 상품 (auctions) & 가격 단계 (price_tiers)
--    상대 시각(NOW())을 사용해 언제 초기화해도 시연이 동일하게 동작함
-- -----------------------------------------------------------------------------
INSERT INTO auctions (
    auction_id, store_id, title, weight_grams,
    original_price, current_price, total_qty, remain_qty,
    status, pickup_deadline
) VALUES
-- SC-03 동시 낙찰 경합 시연용 (잔여 수량 1개)
(101, 10, '마감 크루아상 모둠팩',     450, 18000,  9000, 5, 1, 'OPEN', NOW() + INTERVAL '4 hours'),
-- SC-04 오류 롤백 및 노쇼 시연용 (잔여 수량 3개)
(102, 11, '오늘의 4종 집반찬 세트',   600, 14000,  7000, 5, 3, 'OPEN', NOW() + INTERVAL '4 hours'),
-- FUNC-05 자동 가격 인하 배치 시연용 (현재가 10000원, 도래한 7500원 단계 존재)
(103, 10, '소금빵·스콘 마감팩',       400, 16000, 10000, 6, 4, 'OPEN', NOW() + INTERVAL '5 hours'),
-- 복합 검색 시연용 (서대문구 카페)
(104, 12, '샌드위치·디저트 마감박스', 380, 15000,  8500, 4, 4, 'OPEN', NOW() + INTERVAL '5 hours'),
-- 복합 검색 시연용 (성동구 베이커리)
(105, 14, '천연발효 사워도우 하프팩', 500, 17000,  9500, 3, 2, 'OPEN', NOW() + INTERVAL '3 hours');

INSERT INTO price_tiers (auction_id, step_no, effective_at, tier_price) VALUES
-- auction 101 가격 단계
(101, 1, NOW() - INTERVAL '1 hour',     12000),
(101, 2, NOW() - INTERVAL '10 minutes',  9000),
(101, 3, NOW() + INTERVAL '30 minutes',  6000),
-- auction 102 가격 단계
(102, 1, NOW() - INTERVAL '1 hour',      9000),
(102, 2, NOW() - INTERVAL '15 minutes',  7000),
(102, 3, NOW() + INTERVAL '45 minutes',  5000),
-- auction 103 가격 단계 (2단계 7500원이 이미 도래 → 배치 실행 시 즉시 인하 대상)
(103, 1, NOW() - INTERVAL '1 hour',     10000),
(103, 2, NOW() - INTERVAL '5 minutes',   7500),
(103, 3, NOW() + INTERVAL '1 hour',      5500),
-- auction 104, 105 가격 단계
(104, 1, NOW() - INTERVAL '30 minutes',  8500),
(104, 2, NOW() + INTERVAL '1 hour',      6500),
(105, 1, NOW() - INTERVAL '20 minutes',  9500),
(105, 2, NOW() + INTERVAL '40 minutes',  7000);

-- -----------------------------------------------------------------------------
-- 4. 시연용 확정 주문 (orders) 및 픽업 코드 (pickup_codes)
-- -----------------------------------------------------------------------------
INSERT INTO orders (order_id, auction_id, user_id, quantity, unit_price, total_price, order_status, ordered_at) VALUES
-- 픽업 인증(FUNC-06) 또는 노쇼 재출품(FUNC-07) 시연용
(501, 101, 5, 1, 9000, 9000, 'CONFIRMED', NOW() - INTERVAL '20 minutes'),
-- 누적 노쇼 2회 회원(user_id=9)의 주문 → 노쇼 처리 시 3회 도달하여 자동 정지 시연용
(502, 102, 9, 1, 7000, 7000, 'CONFIRMED', NOW() - INTERVAL '30 minutes');

INSERT INTO pickup_codes (order_id, code_value, expires_at, verified_at) VALUES
(501, 'LB8K4Q2M', NOW() + INTERVAL '4 hours', NULL),
(502, 'LB9N3T5W', NOW() + INTERVAL '4 hours', NULL);

-- -----------------------------------------------------------------------------
-- 5. 인덱스 성능 검증(EXPLAIN ANALYZE)용 대량 이력 데이터
--    - 과거/진행 역경매 300건 (auction_id 1001 ~ 1300)
--    - 과거 주문 이력 1,500건 (order_id 1001 ~ 2500) + 픽업 코드 + 노쇼 패널티
-- -----------------------------------------------------------------------------
INSERT INTO auctions (
    auction_id, store_id, title, weight_grams,
    original_price, current_price, total_qty, remain_qty,
    status, pickup_deadline, created_at, updated_at
)
SELECT
    1000 + g,
    10 + (g % 5),
    '마감 스페셜 패키지 #' || g,
    300 + ((g * 37) % 500),
    12000 + ((g % 8) * 1000),
    6000 + ((g % 6) * 1000),
    10,
    CASE WHEN g <= 240 THEN 0 ELSE (1 + (g % 4)) END,
    CASE WHEN g <= 240 THEN 'CLOSED' ELSE 'OPEN' END,
    CASE WHEN g <= 240 THEN NOW() - ((g % 30) || ' days')::interval
         ELSE NOW() + INTERVAL '6 hours' END,
    NOW() - ((g % 30) || ' days')::interval - INTERVAL '3 hours',
    NOW() - ((g % 30) || ' days')::interval
FROM generate_series(1, 300) AS g;

INSERT INTO orders (
    order_id, auction_id, user_id, quantity,
    unit_price, total_price, order_status, ordered_at
)
SELECT
    1000 + g,
    1001 + (g % 240),
    11 + (g % 40),
    1 + (g % 2),
    6000 + ((g % 6) * 1000),
    (1 + (g % 2)) * (6000 + ((g % 6) * 1000)),
    CASE
        WHEN g % 10 = 0 THEN 'NO_SHOW'
        WHEN g % 25 = 0 THEN 'CANCELLED'
        ELSE 'PICKED_UP'
    END,
    NOW() - (((g % 28) + 1) || ' days')::interval + ((g % 12) || ' hours')::interval
FROM generate_series(1, 1500) AS g;

INSERT INTO pickup_codes (order_id, code_value, expires_at, verified_at)
SELECT
    o.order_id,
    'LB' || LPAD(o.order_id::text, 6, '0'),
    o.ordered_at + INTERVAL '3 hours',
    CASE WHEN o.order_status = 'PICKED_UP' THEN o.ordered_at + INTERVAL '1 hour' ELSE NULL END
FROM orders o
WHERE o.order_id >= 1001;

INSERT INTO noshow_penalties (user_id, order_id, reason, created_at)
SELECT
    o.user_id,
    o.order_id,
    '픽업 마감 시각 초과 미수령',
    o.ordered_at + INTERVAL '3 hours'
FROM orders o
WHERE o.order_id >= 1001
  AND o.order_status = 'NO_SHOW';

-- -----------------------------------------------------------------------------
-- 6. 시퀀스 동기화 (이후 INSERT 시 PK 충돌 방지)
-- -----------------------------------------------------------------------------
SELECT setval(pg_get_serial_sequence('users', 'user_id'), COALESCE((SELECT MAX(user_id) FROM users), 1));
SELECT setval(pg_get_serial_sequence('stores', 'store_id'), COALESCE((SELECT MAX(store_id) FROM stores), 1));
SELECT setval(pg_get_serial_sequence('auctions', 'auction_id'), COALESCE((SELECT MAX(auction_id) FROM auctions), 1));
SELECT setval(pg_get_serial_sequence('price_tiers', 'tier_id'), COALESCE((SELECT MAX(tier_id) FROM price_tiers), 1));
SELECT setval(pg_get_serial_sequence('orders', 'order_id'), COALESCE((SELECT MAX(order_id) FROM orders), 1));
SELECT setval(pg_get_serial_sequence('pickup_codes', 'pickup_code_id'), COALESCE((SELECT MAX(pickup_code_id) FROM pickup_codes), 1));
SELECT setval(pg_get_serial_sequence('noshow_penalties', 'penalty_id'), COALESCE((SELECT MAX(penalty_id) FROM noshow_penalties), 1));

COMMIT;

ANALYZE;

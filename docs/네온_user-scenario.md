# 사용자 시나리오 — LastBite (네덜란드식 역경매 기반 마감 임박 식품 떨이 플랫폼)

| 항목 | 내용 |
|---|---|
| 팀명 | 네온 |
| 팀원 (이름/학번) | 정규민 / 2023111999 |
| 제출일 | 2026-11-30 |
| 문서 버전 | v1 |

## 1. 프로젝트 개요

동네 베이커리, 반찬가게, 카페 등 소규모 식품 매장은 영업 마감 시간 직전에 팔리지 않은 신선 식품을 매일 대량 폐기하고 있으며, 소비자는 마감 할인 정보를 실시간으로 알기 어렵다. **LastBite**는 마감 시간이 다가올수록 가격이 단계적으로 하락하는 **네덜란드식 역경매(Dutch Auction)** 방식을 도입하여, 매장이 마감 임박 패키지를 등록하고 소비자가 원하는 가격 시점에 선착순으로 즉시 낙찰·픽업할 수 있도록 돕는 시스템이다. PostgreSQL을 기반으로 매장·역경매 상품·할인 가격 단계·낙찰 주문·1회용 픽업 코드·노쇼 패널티 데이터를 정규화하여 관리하며, 한정 수량 동시 낙찰과 가격 변동 시점의 경쟁 상태를 트랜잭션과 행 잠금으로 안전하게 제어한다.

## 2. 사용자

| 사용자 | 설명 | 데이터 접근 범위 |
|---|---|---|
| 소비자 (`CUSTOMER`) | 마감 임박 역경매 상품을 검색하고, 현재가 기준으로 즉시 낙찰하여 1회용 픽업 코드를 발급받아 매장에서 수령하는 일반 회원 | `stores`, `auctions`, `price_tiers` 조회 / 본인 `orders`, `pickup_codes`, `noshow_penalties` 조회 및 낙찰 주문 등록 |
| 점주 (`OWNER`) | 입점 매장을 등록하고 마감 임박 역경매 상품과 시간대별 할인 가격표를 관리하며, 소비자의 픽업 코드를 인증하고 노쇼를 처리하는 매장 운영자 | 본인 `stores` 등록·수정 / 본인 매장의 `auctions`, `price_tiers` 등록·수정 / 본인 매장 `orders`, `pickup_codes` 조회·상태 변경 및 통계 조회 |
| 시스템 배치 / 관리자 (`ADMIN`) | 시간 도래 시 역경매 가격 단계를 자동 인하하고, 픽업 기한이 지난 미수령 주문을 노쇼 처리하며 전체 플랫폼 데이터를 모니터링하는 역할 | 전체 테이블 조회 / `auctions.current_price` 자동 갱신 / `orders`, `noshow_penalties`, `users` 노쇼 제재 처리 |

## 3. 시나리오

### SC-01. 점주의 마감 임박 역경매 등록 및 시간대별 가격 단계 설정 (정상)

- **사용자**: 점주 (`OWNER`, 마포구 베이커리 운영자)
- **상황**: 영업 마감 2시간 전(19:00), 당일 판매되지 않은 크루아상·바게트 모둠 패키지 5세트가 남아 있어 폐기를 줄이기 위해 역경매로 등록하려 한다.
- **목표**: 정가 18,000원짜리 패키지를 19:00에는 12,000원, 20:00에는 9,000원, 20:30에는 6,000원으로 내려가는 역경매 상품과 가격 단계를 한 번에 등록한다.

**진행 흐름**

1. 점주가 상품명, 중량(g), 정가, 시작가, 총 수량, 픽업 마감 시각 및 시간대별 할인 가격 단계(3단계)를 입력해 등록 명령을 실행한다.
2. 응용 프로그램은 단일 트랜잭션을 시작하여 `stores` 테이블에서 해당 점주의 매장 소유 권한을 확인한다.
3. `auctions` 테이블에 신규 역경매 행을 `status = 'OPEN'`, `remain_qty = total_qty`로 삽입하고 생성된 `auction_id`를 반환받는다.
4. `price_tiers` 테이블에 3개의 시간대별 가격 단계 행을 순서(`step_no`)대로 삽입한다.
5. 모든 제약조건(`current_price <= original_price`, `tier_price > 0`, `step_no` 중복 없음 등)이 통과되면 트랜잭션을 커밋하고 등록 결과를 출력한다.

**실행 예시**

```bash
$ python -m lastbite auction create \
  --owner-id 2 --store-id 10 \
  --title "마감 크루아상 모둠팩" --weight 450 \
  --original-price 18000 --start-price 12000 --qty 5 \
  --deadline "2026-11-30 21:00:00+09" \
  --tiers "1:2026-11-30 19:00+09:12000,2:2026-11-30 20:00+09:9000,3:2026-11-30 20:30+09:6000"
[OK] 역경매 등록 완료 (auction_id=101, status=OPEN, remain_qty=5, current_price=12000원, 가격 단계 3건)
```

**결과**: `auctions` 테이블에 `auction_id=101` 행 1건이 추가되고, `price_tiers` 테이블에 `auction_id=101`을 참조하는 3건의 행이 원자적으로 저장된다.

---

### SC-02. 소비자의 복합 조건 검색 후 즉시 낙찰 및 1회용 픽업 코드 발급 (정상)

- **사용자**: 소비자 (`CUSTOMER`, `user_id=5`)
- **상황**: 20:05경 마포구 인근 베이커리 중 현재가 10,000원 이하인 마감 임박 상품을 검색하여 1세트를 즉시 낙찰받으려 한다.
- **목표**: 조건에 맞는 역경매를 조회하고, 현재가(9,000원)를 확인한 뒤 낙찰 주문과 1회용 픽업 코드를 안전하게 발급받는다.

**진행 흐름**

1. 소비자가 지역(`마포구`), 업종(`BAKERY`), 최대 가격(`10000`) 조건으로 진행 중인 역경매 목록을 검색한다. 응용 프로그램은 `auctions`와 `stores`를 조인해 잔여 수량이 1 이상이고 `status = 'OPEN'`인 목록을 현재가 오름차순으로 조회한다.
2. 소비자가 `auction_id=101`(현재가 9,000원)에 대해 1세트 즉시 낙찰을 요청한다.
3. 응용 프로그램은 `REPEATABLE READ` 트랜잭션을 시작하고, `users` 테이블에서 소비자의 이용 정지 여부(`is_suspended = FALSE`)를 확인한다.
4. `SELECT ... FROM auctions WHERE auction_id = $1 FOR UPDATE`로 대상 상품 행을 잠금 조회하여 `status = 'OPEN'`, `remain_qty >= 1`, 그리고 소비자가 확인한 예상 단가(`expected_price = 9000`)와 DB의 `current_price`가 일치하는지 검증한다.
5. `auctions.remain_qty`를 1 차감하고(0이 되면 `status = 'SOLD_OUT'`으로 전환), `orders` 테이블에 낙찰 단가 스냅샷(`unit_price = 9000`)과 함께 주문 행을 추가한다.
6. `pickup_codes` 테이블에 8자리 고유 픽업 코드(`code_value`)와 만료 시각(`pickup_deadline`)을 저장한 뒤 `COMMIT`한다.

**실행 예시**

```bash
$ python -m lastbite auction search --district "마포구" --category BAKERY --max-price 10000
ID   | 매장명          | 상품명               | 현재가   | 잔여 | 픽업 마감
101  | 망원버터하우스   | 마감 크루아상 모둠팩  | 9,000원  | 5    | 2026-11-30 21:00

$ python -m lastbite bid place --user-id 5 --auction-id 101 --qty 1 --expected-price 9000
[OK] 낙찰 완료 (order_id=501, unit_price=9000원, total_price=9000원, pickup_code=LB8K4Q2M)
```

**결과**: `auctions(auction_id=101)`의 `remain_qty`가 5에서 4로 감소하고, `orders`에 `order_id=501`(`CONFIRMED`) 1건과 `pickup_codes`에 해당 주문의 1회용 코드 1건이 생성된다.

---

### SC-03. 잔여 수량 1개 역경매 동시 낙찰 경합 및 가격 인하 충돌 (예외 상황 — 동시성)

- **사용자**: 소비자 A (`user_id=6`), 소비자 B (`user_id=7`), 시스템 배치 (`ADMIN`)
- **상황**: `auction_id=101`의 잔여 수량이 **1개** 남은 시점(20:30)에 소비자 A와 소비자 B가 동시에 1개씩 낙찰을 요청하며, 거의 동시에 가격 인하 배치가 현재가를 9,000원에서 6,000원으로 갱신하려 한다.
- **기대 동작**:
  - 동시 낙찰 요청 2건 중 **단 1건만 성공**하고, 나머지 1건은 초과 판매(갱신 손실) 없이 `재고 부족(SOLD_OUT)` 오류를 반환하며 롤백되어야 한다.
  - 만약 가격 인하 배치가 먼저 커밋되어 현재가가 6,000원으로 바뀐 상태에서 9,000원 기준으로 요청한 소비자가 진입했다면, 예상 단가 불일치(`PriceChangedError`)를 안내하고 재확인을 유도하거나 최신가로 안전하게 처리한다.

**진행 흐름**

1. 세션 A와 세션 B가 거의 동시에 `auction_id=101`에 대해 `BEGIN ISOLATION LEVEL REPEATABLE READ`로 낙찰 트랜잭션을 시작한다.
2. 세션 A가 먼저 `SELECT ... FROM auctions WHERE auction_id = 101 FOR UPDATE`로 행 잠금을 획득하고, 세션 B는 해당 행의 잠금이 해제될 때까지 대기한다.
3. 세션 A는 `remain_qty = 1`을 확인하고 `remain_qty = 0`, `status = 'SOLD_OUT'`으로 갱신한 뒤 주문 및 픽업 코드를 생성하고 `COMMIT`한다.
4. 잠금이 풀린 세션 B는 `REPEATABLE READ` 환경에서 선행 트랜잭션의 행 갱신을 감지해 PostgreSQL 직렬화 오류(`SQLSTATE 40001`, `could not serialize access due to concurrent update`)를 받거나, 재시도 시 `remain_qty = 0` / `status = 'SOLD_OUT'`을 확인하고 즉시 `ROLLBACK`한다.
5. 가격 인하 배치 역시 `WHERE status = 'OPEN'` 조건으로 갱신하므로 이미 매진된 `auction_id=101`의 가격을 잘못 변경하지 않는다.

**실행 예시**

```bash
$ python -m lastbite test concurrent-bid --auction-id 101 --users 6,7 --expected-price 9000
[Session user_id=6] [OK] 낙찰 완료 (order_id=505, pickup_code=LB9X2P7R)
[Session user_id=7] [FAIL] 낙찰 실패: 잔여 수량이 부족하여 매진되었습니다. (ROLLBACK 완료)

$ psql -d lastbite -c "SELECT auction_id, remain_qty, status FROM auctions WHERE auction_id = 101;"
 auction_id | remain_qty |  status
------------+------------+----------
        101 |          0 | SOLD_OUT
```

**결과**: 잔여 수량 1개에 대해 `orders`와 `pickup_codes`에는 정확히 1건만 생성되며, `auctions.remain_qty`는 음수가 되지 않고 정확히 `0` (`SOLD_OUT`)을 유지한다.

---

### SC-04. 낙찰 트랜잭션 도중 오류 발생 롤백 및 노쇼 처리·재출품 (예외 상황 — 장애 복구 및 업무 예외)

- **사용자**: 소비자 (`user_id=8`), 점주 (`OWNER`)
- **상황**:
  1. (장애 롤백) 소비자 8이 `auction_id=102`(잔여 수량 3)를 낙찰하는 도중, 재고 차감과 주문 삽입 이후 `pickup_codes` 생성 단계에서 중복 코드 제약조건 위반 또는 강제 예외가 발생한다.
  2. (노쇼 처리) 정상 낙찰 후 픽업 마감 시각이 지나도록 미수령한 주문(`order_id=501`)에 대해 점주가 노쇼 처리를 실행한다.
- **기대 동작**:
  1. 픽업 코드 생성 실패 시 앞서 수행된 `auctions.remain_qty` 차감과 `orders` 삽입이 모두 `ROLLBACK`되어 반쯤 반영된 고아 주문이나 재고 누수가 남지 않아야 한다.
  2. 노쇼 처리 시 주문 상태를 `NO_SHOW`로 변경하고, `noshow_penalties`에 기록하며, `users.noshow_count`를 1 증가(3회 도달 시 `is_suspended = TRUE`)시키고, 마감 전 재출품 가능한 경우 `auctions.remain_qty`를 복구하는 전체 과정을 원자적으로 처리한다.

**진행 흐름**

1. 소비자 8의 낙찰 트랜잭션에서 `auctions.remain_qty`를 3 → 2로 차감하고 `orders`에 행을 삽입한다.
2. `pickup_codes` 삽입 단계에서 테스트용 오류(`--simulate-error`)가 발생하여 예외가 던져진다.
3. 응용 프로그램의 예외 처리 블록이 `ROLLBACK`을 실행하고 오류 메시지를 반환한다. DB 확인 시 `remain_qty`는 여전히 3이며 `orders`에 미완성 주문이 남지 않는다.
4. 이후 점주가 미수령 주문(`order_id=501`)에 대해 노쇼 처리를 실행하면, 단일 트랜잭션 내에서 `orders` 잠금 확인(`CONFIRMED`) → 상태 `NO_SHOW` 변경 → `noshow_penalties` 삽입 → `users.noshow_count` 증가 및 정지 여부 갱신 → 재출품 시 `auctions.remain_qty` 복구를 수행하고 `COMMIT`한다.

**실행 예시**

```bash
$ python -m lastbite bid place --user-id 8 --auction-id 102 --qty 1 --expected-price 7000 --simulate-error
[ERROR] 픽업 코드 생성 중 오류가 발생하여 전체 거래가 취소(ROLLBACK)되었습니다.

$ python -m lastbite order noshow --owner-id 2 --order-id 501 --relist
[OK] 노쇼 처리 완료 (order_id=501 → NO_SHOW, user_id=5 누적 노쇼 1회, auction_id=101 잔여 수량 +1 복구)
```

**결과**: 오류 시뮬레이션 후 `auctions(102)`의 재고와 `orders` 건수는 트랜잭션 이전과 완전히 동일하다. 노쇼 처리 후에는 주문 상태·패널티 이력·회원 누적 카운트·상품 재고가 모두 일관되게 갱신된다.

---

## 4. UML 다이어그램

### 4.1 유스케이스 다이어그램

```mermaid
flowchart LR
    Customer(["소비자<br/>(CUSTOMER)"])
    Owner(["점주<br/>(OWNER)"])
    Batch(["시스템 배치/관리자<br/>(ADMIN)"])

    subgraph LastBite["LastBite 역경매 마감 식품 플랫폼"]
        UC1(("UC-01<br/>회원·매장 등록"))
        UC2(("UC-02<br/>역경매·가격 단계 등록"))
        UC3(("UC-03<br/>마감 역경매 복합 검색"))
        UC4(("UC-04<br/>현재가 즉시 낙찰 및<br/>픽업 코드 발급"))
        UC5(("UC-05<br/>시간대별 자동 가격 인하"))
        UC6(("UC-06<br/>픽업 코드 인증 및 수령"))
        UC7(("UC-07<br/>노쇼 패널티·재출품 처리"))
        UC8(("UC-08<br/>폐기 절감·낙찰 통계 조회"))
    end

    Customer --> UC1
    Customer --> UC3
    Customer --> UC4

    Owner --> UC1
    Owner --> UC2
    Owner --> UC6
    Owner --> UC7
    Owner --> UC8

    Batch --> UC5
    Batch --> UC7
    Batch --> UC8
```

### 4.2 시퀀스 다이어그램 — 정상 즉시 낙찰 및 픽업 코드 발급 (`SC-02`)

```mermaid
sequenceDiagram
    actor C as 소비자 (CUSTOMER)
    participant App as LastBite App (Python/psycopg)
    participant DB as PostgreSQL 16 (lastbite)

    C->>App: 즉시 낙찰 요청 (user_id, auction_id, qty, expected_price)
    App->>DB: BEGIN ISOLATION LEVEL REPEATABLE READ
    App->>DB: QRY-06: SELECT is_suspended FROM users WHERE user_id = $1
    DB-->>App: is_suspended = FALSE
    App->>DB: QRY-07: SELECT current_price, remain_qty, status, pickup_deadline<br/>FROM auctions WHERE auction_id = $1 FOR UPDATE
    DB-->>App: current_price=9000, remain_qty=5, status='OPEN'
    Note over App: 상태(OPEN), 잔여수량(>=qty),<br/>예상단가(9000==current_price) 검증
    App->>DB: QRY-08: UPDATE auctions SET remain_qty = remain_qty - $1,<br/>status = CASE WHEN remain_qty - $1 = 0 THEN 'SOLD_OUT' ELSE status END<br/>WHERE auction_id = $2
    DB-->>App: 1 row updated
    App->>DB: QRY-09: INSERT INTO orders (...) VALUES (...) RETURNING order_id
    DB-->>App: order_id = 501
    App->>DB: QRY-10: INSERT INTO pickup_codes (order_id, code_value, expires_at) VALUES (...)
    DB-->>App: 1 row inserted
    App->>DB: COMMIT
    DB-->>App: COMMIT OK
    App-->>C: 낙찰 완료 (order_id=501, pickup_code=LB8K4Q2M)
```

### 4.3 시퀀스 다이어그램 — 동시 낙찰 경합 및 오류 롤백 (`SC-03`, `SC-04`)

```mermaid
sequenceDiagram
    actor A as 소비자 A (user_id=6)
    actor B as 소비자 B (user_id=7)
    participant App as LastBite App
    participant DB as PostgreSQL 16

    par 동시 낙찰 요청 (remain_qty = 1)
        A->>App: 낙찰 요청 (auction_id=101, qty=1)
        App->>DB: [Tx A] BEGIN ISOLATION LEVEL REPEATABLE READ
        App->>DB: [Tx A] SELECT ... FROM auctions WHERE auction_id=101 FOR UPDATE
        DB-->>App: [Tx A] 행 잠금 획득 (remain_qty=1)
    and
        B->>App: 낙찰 요청 (auction_id=101, qty=1)
        App->>DB: [Tx B] BEGIN ISOLATION LEVEL REPEATABLE READ
        App->>DB: [Tx B] SELECT ... FROM auctions WHERE auction_id=101 FOR UPDATE
        Note over DB: Tx A 커밋 전까지 Tx B 행 잠금 대기
    end

    App->>DB: [Tx A] UPDATE auctions (remain_qty=0, status='SOLD_OUT')<br/>+ INSERT orders + INSERT pickup_codes
    App->>DB: [Tx A] COMMIT
    DB-->>App: [Tx A] COMMIT OK
    App-->>A: 낙찰 성공 (order_id=505)

    DB-->>App: [Tx B] ERROR 40001 (concurrent update) 또는 remain_qty=0 확인
    App->>DB: [Tx B] ROLLBACK
    DB-->>App: [Tx B] ROLLBACK OK
    App-->>B: 낙찰 실패: 매진되었습니다.
```

---

## 5. 시스템 구조

### 5.1 구성 요소

```text
[소비자 / 점주 / 배치]
         │ (CLI 명령 또는 HTTP API 요청)
         ▼
[LastBite 응용 프로그램 (Python 3.12 + FastAPI/Click + psycopg 3)]
         │  - Prepared Statement (매개변수화 질의)로 SQL 인젝션 방지
         │  - 업무 단위 트랜잭션 경계 제어 및 예외 시 자동 ROLLBACK
         ▼
[PostgreSQL 16 (DB: lastbite)]
         └─ 7개 정규화 테이블, 제약조건, B-Tree 복합 인덱스, 행 잠금/MVCC
```

| 구성 요소 | 역할 | 사용 기술 |
|---|---|---|
| 응용 프로그램 (CLI / API) | 사용자 입력 검증, 비밀번호 해시, 비즈니스 로직 및 트랜잭션 제어 | Python 3.12, FastAPI / Typer(Click), bcrypt |
| DB 드라이버 | PostgreSQL 연결 풀 관리, 매개변수화 질의(Prepared Statement) 실행 | `psycopg` (v3.2), `psycopg_pool` |
| 데이터베이스 | 스키마·무결성 제약조건 보장, MVCC 격리 수준 및 행 잠금, 인덱스 조회 | PostgreSQL 16 |

### 5.2 테이블 구성

> 상세 속성 자료형과 관계는 별도 제출 파일 `네온_erd.pdf`에 표기하였으며, 테이블 이름은 ERD와 완전히 동일하다.

| 테이블 | 설명 | 기본키 | 외래키 | 주요 제약조건 (UNIQUE, CHECK, NOT NULL) |
|---|---|---|---|---|
| `users` | 소비자·점주·관리자 회원 정보 | `user_id` | 없음 | `email` UNIQUE NOT NULL, `phone` UNIQUE NOT NULL, `CHECK (role IN ('CUSTOMER','OWNER','ADMIN'))`, `CHECK (noshow_count >= 0)` |
| `stores` | 입점 매장 정보 | `store_id` | `owner_id` → `users(user_id)` | `store_name`, `district`, `closing_time` NOT NULL, `CHECK (category IN ('BAKERY','SIDEDISH','CAFE','GROCERY'))` |
| `auctions` | 마감 임박 역경매 상품 | `auction_id` | `store_id` → `stores(store_id)` | `CHECK (weight_grams > 0)`, `CHECK (original_price > 0)`, `CHECK (current_price > 0 AND current_price <= original_price)`, `CHECK (total_qty > 0)`, `CHECK (remain_qty >= 0 AND remain_qty <= total_qty)`, `CHECK (status IN ('OPEN','SOLD_OUT','CLOSED','CANCELLED'))` |
| `price_tiers` | 역경매 시간대별 자동 할인 가격표 | `tier_id` | `auction_id` → `auctions(auction_id)` | `UNIQUE (auction_id, step_no)`, `UNIQUE (auction_id, effective_at)`, `CHECK (step_no >= 1)`, `CHECK (tier_price > 0)` |
| `orders` | 소비자의 역경매 낙찰 주문 | `order_id` | `auction_id` → `auctions(auction_id)`, `user_id` → `users(user_id)` | `CHECK (quantity > 0)`, `CHECK (unit_price > 0)`, `CHECK (total_price = quantity * unit_price)`, `CHECK (order_status IN ('CONFIRMED','PICKED_UP','NO_SHOW','CANCELLED'))` |
| `pickup_codes` | 주문별 1회용 픽업 인증 코드 (1:1) | `pickup_code_id` | `order_id` → `orders(order_id)` | `order_id` UNIQUE NOT NULL, `code_value` UNIQUE NOT NULL, `expires_at` NOT NULL |
| `noshow_penalties` | 노쇼 위반 패널티 이력 | `penalty_id` | `user_id` → `users(user_id)`, `order_id` → `orders(order_id)` | `order_id` UNIQUE NOT NULL (동일 주문 중복 패널티 방지), `reason` NOT NULL |

- **정규화 수준**: **3NF(제3정규형)** 준수. 모든 비키 속성은 기본키에만 완전 함수 종속하며 이행적 함수 종속을 제거하였다.
  - `orders.unit_price`는 역경매 특성상 `auctions.current_price`가 시간에 따라 계속 변동하므로, 낙찰 확정 시점의 거래 단가를 보존하기 위한 **스냅샷 속성**이다.
  - `users.noshow_count`는 매 낙찰 요청마다 `noshow_penalties`를 집계하지 않고 빠르게 정지 여부를 판별하기 위한 **제한적 반정규화 컬럼**이며, 노쇼 처리 트랜잭션 내에서 `noshow_penalties` 삽입과 원자적으로 동기화하여 불일치 위험을 통제한다.

### 5.3 트랜잭션·동시성 처리

| 작업 | 트랜잭션 범위 (포함되는 질의 ID) | 격리 수준 · 잠금 방식 | 사용 이유 |
|---|---|---|---|
| 역경매·가격 단계 일괄 등록 | `QRY-03`, `QRY-04` | `READ COMMITTED` | 상품 본체와 할인 단계 중 일부만 저장되는 부분 반영 방지 |
| 현재가 즉시 낙찰 및 픽업 코드 발급 | `QRY-06` ~ `QRY-10` | `REPEATABLE READ` + `SELECT ... FOR UPDATE` (`auctions` 행 잠금) | 잔여 수량 동시 차감 시 갱신 손실(초과 판매) 차단 및 가격 인하 트랜잭션과의 단가 불일치(Non-Repeatable Read) 방지 |
| 시간대별 자동 가격 인하 배치 | `QRY-11`, `QRY-12` | `READ COMMITTED` + `FOR UPDATE SKIP LOCKED` | 낙찰 처리 중인 행과 교착 상태(Deadlock)를 피하면서 도래한 가격 단계를 안전하게 반영 |
| 픽업 코드 인증 및 수령 완료 | `QRY-13`, `QRY-14` | `READ COMMITTED` + `SELECT ... FOR UPDATE` (`orders`, `pickup_codes`) | 동일 픽업 코드의 동시 중복 인증 방지 및 주문·코드 상태 원자적 갱신 |
| 노쇼 패널티 부과 및 재고 복구 | `QRY-15` ~ `QRY-18` | `READ COMMITTED` + 고정 순서 행 잠금(`orders` → `users` → `auctions`) | 주문 상태 변경·패널티 기록·누적 횟수 증가·재고 복구의 원자성 보장 및 잠금 순서 고정으로 교착 상태 예방 |

### 5.4 인덱스

| 인덱스 | 테이블(컬럼) | 사용하는 질의 ID | 이유 |
|---|---|---|---|
| `idx_stores_district_category` | `stores(district, category)` | `QRY-05`, `QRY-19` | 소비자의 지역·업종 복합 조건 검색 및 통계 필터링 가속 |
| `idx_auctions_open_price` | `auctions(status, current_price, pickup_deadline)` | `QRY-05` | 진행 중(`OPEN`) 역경매의 최대가 필터 및 가격 오름차순 정렬 시 Index Scan 유도 |
| `idx_price_tiers_effective` | `price_tiers(effective_at, auction_id)` | `QRY-11` | 자동 가격 인하 배치에서 적용 시각이 도래한 가격 단계를 빠르게 탐색 |
| `idx_orders_user_status_time` | `orders(user_id, order_status, ordered_at DESC)` | `QRY-19` | 회원별 주문 이력 및 기간별 낙찰·폐기 절감 집계 성능 개선 (1,000행 이상 이력 데이터에서 `EXPLAIN ANALYZE` 비교 예정) |
| `idx_orders_auction_status` | `orders(auction_id, order_status)` | `QRY-15`, `QRY-19` | 역경매별 확정·수령·노쇼 주문 집계 및 마감 일괄 처리 가속 |

### 5.5 실행 환경과 초기화 절차

- **PostgreSQL 버전**: PostgreSQL 16
- **응용 프로그램 환경**: Python 3.12 (`pip install -r requirements.txt`), 접속 정보는 `.env` 환경변수(`DATABASE_URL`)로 분리
- **데이터베이스 및 스키마 생성**:
  ```bash
  createdb lastbite
  psql -d lastbite -f sql/schema.sql
  ```
- **초기 데이터(시드) 입력** (인덱스 성능 검증용 이력 데이터 1,000행 이상 포함):
  ```bash
  psql -d lastbite -f sql/seed.sql
  ```
- **프로그램 실행 및 동시성 테스트**:
  ```bash
  python -m lastbite --help
  python -m lastbite test concurrent-bid --auction-id 101 --users 6,7 --expected-price 9000
  ```

## 6. 역할 분담

| 팀원 | 담당 |
|---|---|
| 정규민 / 2023111999 | 요구사항 분석, ERD·스키마 설계, SQL 및 인덱스 최적화, Python 응용 프로그램 구현, 동시성·롤백 검증 및 시연 전체 (`FEAT-01` ~ `FEAT-08`) |

## 7. 기타 메모

- 결제 수단 연동 및 SMS 알림 발송은 프로젝트 범위에 맞게 모의(Mock) 처리하고, 데이터베이스 설계·트랜잭션 무결성·동시성 제어 검증에 집중한다.
- 시연 시 `EXPLAIN ANALYZE`를 활용하여 복합 검색(`QRY-05`)과 기간별 폐기 절감 통계(`QRY-19`)의 인덱스 적용 전후 실행 계획을 비교 제시한다.

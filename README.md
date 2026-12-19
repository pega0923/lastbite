# LastBite — 네덜란드식 역경매 기반 마감 임박 식품 판매 플랫폼

> **팀명**: 네온 (정규민 / 2023111999) · **GitHub**: https://github.com/pega0923/lastbite

## 1. 주제와 주요 기능

**LastBite**는 영업 마감 시간이 다가올수록 가격이 단계적으로 자동 하락하는 네덜란드식 역경매(더치 옥션) 방식으로 동네 매장의 마감 임박 식품을 판매하는 플랫폼입니다.
점주는 마감 상품과 시간대별 할인 가격표(`price_tiers`)를 한 번만 등록하면 되고, 소비자는 지역·업종·가격 복합 검색 후 선착순으로 즉시 낙찰해 1회용 픽업 코드로 수령합니다.
PostgreSQL 트랜잭션(`REPEATABLE READ`, `FOR UPDATE`, `FOR UPDATE SKIP LOCKED`)과 3NF 스키마·복합 인덱스로 초과 판매 방지, 가격 변동 정합성, 오류 시 롤백, 노쇼 3회 자동 정지 및 폐기 절감량(kg) 통계를 구현했습니다.

---

## 2. 실행 환경

- **DBMS**: PostgreSQL 16 (실습 서버 내부 `127.0.0.1:5433` / 외부 `203.252.136.17:15433`)
- **언어 및 버전**: Python 3.12.3
- **주요 라이브러리**: FastAPI 0.115.6, Uvicorn 0.34.0, `psycopg` 3.2.3 (Prepared Statement), Jinja2 3.1.5, bcrypt 4.2.1, Click 8.1.8
- **웹 실행 포트**: `60923` (실습 서버 허용 범위 `60000~60999`)

---

## 3. 저장소 구성

```text
lastbite/
├─ README.md
├─ requirements.txt
├─ .env.example
├─ .gitignore
├─ docs/
│   ├─ 네온_user-scenario.md
│   ├─ 네온_erd.pdf
│   ├─ 네온_spec.xlsx
│   ├─ 네온_report.tex
│   ├─ 네온_report.pdf      (Overleaf XeLaTeX 컴파일 후 추가)
│   ├─ erd.pdf              (보고서 컴파일용 영문 ERD)
│   ├─ usecase.png          (보고서 컴파일용 유스케이스 다이어그램)
│   └─ sequence.png         (보고서 컴파일용 시퀀스 다이어그램)
├─ sql/
│   ├─ schema.sql
│   └─ seed.sql
├─ src/
│   └─ lastbite/            (핵심 비즈니스 로직, CLI, FastAPI 웹 앱)
├─ templates/
│   └─ index.html
└─ slides/
    └─ 네온_LastBite_발표자료.pptx
```

---

## 4. 실행 절차 (처음부터 재현)

### ① 접속 정보 설정 (`.env`)
```bash
cp .env.example .env
# .env 파일의 DATABASE_URL 비밀번호 자리에 본인 DB 비밀번호를 입력합니다.
# 예: DATABASE_URL=postgresql://pega0923:<DB_PASSWORD>@127.0.0.1:5433/pega0923
set -a && source .env && set +a
```

### ② 스키마 생성 및 초기 데이터 입력
```bash
psql "$DATABASE_URL" -P pager=off -f sql/schema.sql
psql "$DATABASE_URL" -P pager=off -f sql/seed.sql
```

### ③ 가상환경 생성 및 패키지 설치
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export PYTHONPATH=src
```

### ④ 웹 프로그램 실행
```bash
uvicorn lastbite.web:app --host 0.0.0.0 --port "${PORT:-60923}"
```
- 브라우저 접속: `http://203.252.136.17:60923`

---

## 5. 시연 상황별 실행 명령어 (`TEST-01` ~ `TEST-06`)

> 아래 명령어는 `source .venv/bin/activate`, `set -a && source .env && set +a`, `export PYTHONPATH=src` 적용 후 실행합니다.

### ① 정상 실행과 결과 검증 (`TEST-01`)
```bash
python -m lastbite auction search --district "마포구" --category BAKERY --max-price 10000
python -m lastbite bid place --user-id 5 --auction-id 104 --qty 1 --expected-price 8500
```

### ② 잘못된 입력 차단 (`TEST-02`)
```bash
# 정가(10,000원) 초과 시작가(15,000원) → CHECK 제약조건(auctions_check) 위반 차단
python -m lastbite auction create \
  --owner-id 2 --store-id 10 \
  --title "정가초과오류상품" --weight 300 \
  --original-price 10000 --start-price 15000 --qty 3 \
  --deadline "2026-12-19 21:00:00+09" \
  --tiers "1:2026-12-17 08:00+09:15000"

# 누적 노쇼 3회 정지 계정(user_id=10) → 낙찰 차단
python -m lastbite bid place --user-id 10 --auction-id 104 --qty 1 --expected-price 8500
```

### ③ 동시 트랜잭션 (`TEST-03`, `TEST-04`)
```bash
# 잔여 수량 1개(auction_id=101)에 2명 동시 낙찰 → 1명만 성공, remain_qty=0 / SOLD_OUT
python -m lastbite test concurrent-bid --auction-id 101 --users 6,7 --expected-price 9000

# 자동 가격 인하 배치(FOR UPDATE SKIP LOCKED) vs 소비자 낙찰 동시 충돌
python -m lastbite test price-race --auction-id 103 --user-id 5 --expected-price 10000
```

### ④ 실행 중 중단과 롤백 (`TEST-05`)
```bash
# 픽업 코드 발급 단계 강제 오류 유발 → 전체 ROLLBACK 및 재고(remain_qty=3) 원복 확인
python -m lastbite bid place --user-id 8 --auction-id 102 --qty 1 --expected-price 7000 --simulate-error
psql "$DATABASE_URL" -P pager=off -c "SELECT auction_id, remain_qty, status FROM auctions WHERE auction_id = 102;"
```

### ⑤ 픽업 인증 · 노쇼 자동 정지 · 인덱스 `EXPLAIN ANALYZE` 비교 (`TEST-06`)
```bash
python -m lastbite order verify --owner-id 2 --code LB8K4Q2M
python -m lastbite order noshow --owner-id 3 --order-id 502 --relist
python -m lastbite test explain-index
python -m lastbite report savings --days 30
```

---

## 6. 시연 동영상

- 시연 동영상 링크: **[업로드 후 YouTube(일부 공개) 또는 Google Drive 링크를 여기에 입력]**

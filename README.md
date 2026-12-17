# LastBite — 네덜란드식 역경매 기반 마감 임박 식품 떨이 플랫폼

- **팀명**: 네온
- **DBMS**: PostgreSQL 16 (실습 서버 내부 `127.0.0.1:5433` / 외부 `203.252.136.17:15433`, DB명 `pega0923`)
- **응용 프로그램**: Python 3.12 + FastAPI + Jinja2 + `psycopg` v3 (Prepared Statement)

---

## 1. 실습 서버 업로드 및 환경 설정

```powershell
# 로컬 PC(PowerShell)에서 실습 서버로 프로젝트 폴더 업로드
scp -P 22222 -r c:\Users\gyumi\Documents\GEMINI\lastbite pega0923@203.252.136.17:~/
```

```bash
# 실습 서버 접속 후
cd ~/lastbite
cp .env.example .env
# .env 파일의 YOUR_DB_PASSWORD를 본인 DB 비밀번호로 수정 (예: nano .env)

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

---

## 2. 데이터베이스 스키마 및 시드 초기화 (재현 절차)

```bash
set -a && source .env && set +a
psql "$DATABASE_URL" -f sql/schema.sql
psql "$DATABASE_URL" -f sql/seed.sql
```

---

## 3. 웹 서버 실행 (포트 60000~60999)

```bash
source .venv/bin/activate
set -a && source .env && set +a
PYTHONPATH=src uvicorn lastbite.web:app --host 0.0.0.0 --port "${PORT:-60923}"
```
- 브라우저 접속: `http://203.252.136.17:60923` (포트 충돌 시 `.env`의 `PORT`를 `60000~60999` 중 다른 번호로 변경)

---

## 4. 최종 시연 검증 명령어 (`TEST-01` ~ `TEST-06`)

> 아래 명령어 실행 전 `source .venv/bin/activate` 및 `export PYTHONPATH=src`를 적용하세요.

### ① 정상 조회 및 즉시 낙찰 (`TEST-01`)
```bash
PYTHONPATH=src python -m lastbite auction search --district "마포구" --category BAKERY --max-price 10000
PYTHONPATH=src python -m lastbite bid place --user-id 5 --auction-id 104 --qty 1 --expected-price 8500
```

### ② 잘못된 입력 · 무결성 제약조건 위반 차단 (`TEST-02`)
```bash
# 정가(10,000원) 초과 시작가(15,000원) → CHECK 제약조건(auctions_check) 위반 차단
PYTHONPATH=src python -m lastbite auction create \
  --owner-id 2 --store-id 10 \
  --title "정가초과오류상품" --weight 300 \
  --original-price 10000 --start-price 15000 --qty 3 \
  --deadline "2026-12-19 21:00:00+09" \
  --tiers "1:2026-12-17 08:00+09:15000"

# 누적 노쇼 3회 정지 계정(user_id=10) → 낙찰 차단
PYTHONPATH=src python -m lastbite bid place --user-id 10 --auction-id 104 --qty 1 --expected-price 8500
```

### ③ 동시 낙찰 경합 — 잔여 수량 1개(`auction_id=101`)에 2명 동시 요청 (`TEST-03`)
```bash
PYTHONPATH=src python -m lastbite test concurrent-bid --auction-id 101 --users 6,7 --expected-price 9000
```

### ④ 가격 인하 배치와 낙찰 동시 충돌 (`TEST-04`)
```bash
PYTHONPATH=src python -m lastbite test price-race --auction-id 103 --user-id 5 --expected-price 10000
```

### ⑤ 트랜잭션 중간 오류 유발 → 전체 롤백 검증 (`TEST-05`)
```bash
PYTHONPATH=src python -m lastbite bid place --user-id 8 --auction-id 102 --qty 1 --expected-price 7000 --simulate-error
```

### ⑥ 픽업 인증 · 노쇼 패널티(3회 자동 정지) 및 재출품 (`TEST-06`)
```bash
PYTHONPATH=src python -m lastbite order verify --owner-id 2 --code LB8K4Q2M
PYTHONPATH=src python -m lastbite order noshow --owner-id 3 --order-id 502 --relist
```

### ⑦ 인덱스 적용 전후 `EXPLAIN ANALYZE` 비교 및 폐기 절감 통계 (`TEST-06`)
```bash
PYTHONPATH=src python -m lastbite test explain-index
PYTHONPATH=src python -m lastbite report savings --days 30
```

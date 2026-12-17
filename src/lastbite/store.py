"""회원 및 매장 관리 (FEAT-01 / FUNC-01 / QRY-01, QRY-02)."""

from __future__ import annotations

import bcrypt
import psycopg

from .errors import PermissionDeniedError


def hash_password(plain_password: str) -> str:
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def register_user(
    conn: psycopg.Connection,
    email: str,
    password: str,
    name: str,
    phone: str,
    role: str = "CUSTOMER",
) -> int:
    """신규 회원 등록 (비밀번호 bcrypt 해시 저장)."""
    pw_hash = hash_password(password)
    with conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO users (email, password_hash, name, phone, role)
            VALUES (%s, %s, %s, %s, %s)
            RETURNING user_id;
            """,
            (email, pw_hash, name, phone, role),
        )
        row = cur.fetchone()
    conn.commit()
    return int(row["user_id"])


def register_store(
    conn: psycopg.Connection,
    owner_id: int,
    store_name: str,
    category: str,
    district: str,
    address: str,
    closing_time: str,
) -> int:
    """FUNC-01: 점주 권한 확인 후 신규 매장 등록 (QRY-01, QRY-02)."""
    with conn.cursor() as cur:
        # QRY-01: 점주 권한 확인 조회
        cur.execute(
            "SELECT role FROM users WHERE user_id = %s;",
            (owner_id,),
        )
        user = cur.fetchone()
        if user is None or user["role"] not in ("OWNER", "ADMIN"):
            conn.rollback()
            raise PermissionDeniedError(
                f"매장 등록 권한이 없습니다 (user_id={owner_id}). OWNER 권한이 필요합니다."
            )

        # QRY-02: 신규 매장 등록
        cur.execute(
            """
            INSERT INTO stores (owner_id, store_name, category, district, address, closing_time)
            VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING store_id;
            """,
            (owner_id, store_name, category, district, address, closing_time),
        )
        row = cur.fetchone()
    conn.commit()
    return int(row["store_id"])

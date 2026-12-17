"""PostgreSQL 연결 및 트랜잭션 유틸리티."""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Iterator

import psycopg
from dotenv import load_dotenv
from psycopg.rows import dict_row

load_dotenv()


def get_database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if not url:
        raise RuntimeError(
            "DATABASE_URL 환경변수가 설정되지 않았습니다. "
            ".env.example을 .env로 복사하고 DB 접속 정보를 입력하세요."
        )
    return url


@contextmanager
def get_connection(
    isolation_level: psycopg.IsolationLevel | None = None,
) -> Iterator[psycopg.Connection]:
    """PostgreSQL 커넥션을 열고 종료 시 안전하게 닫는다."""
    conn = psycopg.connect(
        get_database_url(),
        autocommit=False,
        row_factory=dict_row,
    )
    try:
        if isolation_level is not None:
            conn.isolation_level = isolation_level
        yield conn
    except Exception:
        if not conn.closed:
            conn.rollback()
        raise
    finally:
        if not conn.closed:
            conn.close()

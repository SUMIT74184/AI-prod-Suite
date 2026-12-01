"""
core/db.py
==========
Postgres engine. Use `with transaction() as conn:` for writes and reads;
it commits on success and rolls back on any exception.
"""

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Connection

from app.config import DATABASE_URL

engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_size=5, max_overflow=10, future=True)


@contextmanager
def transaction() -> Iterator[Connection]:
    with engine.begin() as conn:
        yield conn

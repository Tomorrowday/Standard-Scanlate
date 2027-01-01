from __future__ import annotations

import logging
import time
from contextlib import contextmanager
from typing import Callable, Iterator, TypeVar

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

logger = logging.getLogger(__name__)

T = TypeVar("T")


def is_locked_error(exc: BaseException) -> bool:
    """True, если ошибка — временная блокировка SQLite другим соединением."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        message = str(current).lower()
        if "database is locked" in message or "database table is locked" in message:
            return True
        orig = getattr(current, "orig", None)
        if isinstance(orig, BaseException):
            current = orig
            continue
        current = current.__cause__ or current.__context__
    return False


def run_with_db_retry(
    operation: Callable[[], T],
    *,
    attempts: int = 4,
    delay: float = 0.4,
) -> T:
    """Повторяет короткую операцию с БД, если SQLite временно заблокирован."""
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except Exception as exc:  # noqa: BLE001 - проверяем именно блокировку SQLite
            if not is_locked_error(exc) or attempt >= attempts:
                raise
            logger.warning(
                "База данных занята (попытка %s/%s), повторяем операцию", attempt, attempts
            )
            time.sleep(delay)
    raise AssertionError("unreachable")


class Base(DeclarativeBase):
    pass


class Database:
    """Небольшая обёртка над SQLAlchemy для однопользовательского SQLite."""

    def __init__(self, url: str):
        self.url = url
        connect_args = {"check_same_thread": False, "timeout": 15} if url.startswith("sqlite") else {}
        self.engine: Engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)

        if url.startswith("sqlite"):
            @event.listens_for(self.engine, "connect")
            def _set_sqlite_pragma(dbapi_connection, _connection_record):  # pragma: no cover - драйвер
                cursor = dbapi_connection.cursor()
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=15000")
                if ":memory:" not in url:
                    cursor.execute("PRAGMA journal_mode=WAL")
                    cursor.execute("PRAGMA synchronous=NORMAL")
                cursor.close()

        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False, autoflush=False)

    def create_all(self) -> None:
        # Модели должны быть импортированы до вызова.
        from . import models  # noqa: F401
        from scanlate.translator import models as _translator_models  # noqa: F401

        Base.metadata.create_all(self.engine)

    @contextmanager
    def session(self) -> Iterator[Session]:
        session = self.SessionLocal()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def dispose(self) -> None:
        self.engine.dispose()

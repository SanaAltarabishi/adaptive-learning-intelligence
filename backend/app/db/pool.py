from functools import lru_cache
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool
from app.core.config import get_settings


def _configure(conn) -> None:
    register_vector(conn)


@lru_cache
def get_pool() -> ConnectionPool:
    s = get_settings()
    return ConnectionPool(
        s.database_url,
        min_size=2,
        max_size=15,
        max_idle=300,
        max_lifetime=600,
        timeout=15,
        kwargs={"row_factory": dict_row, "prepare_threshold": None},
        configure=_configure,
        open=True,
    )


def close_pool() -> None:
    if get_pool.cache_info().currsize:
        try:
            get_pool().close()
        finally:
            get_pool.cache_clear()

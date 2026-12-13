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
        min_size=1,
        max_size=10,
        check=ConnectionPool.check_connection,
        max_idle=300,
        max_lifetime=600,
        timeout=10,
        kwargs={"row_factory": dict_row, "prepare_threshold": None},
        configure=_configure,
        open=True,
    )

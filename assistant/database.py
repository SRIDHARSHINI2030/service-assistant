"""Work in the database with the rights of the person who is signed in, and with nothing more."""

import atexit
from contextlib import contextmanager
from functools import lru_cache

from psycopg.rows import namedtuple_row
from psycopg_pool import ConnectionPool

from assistant.settings import setting


@lru_cache(maxsize=1)
def pool():
    connections = ConnectionPool(setting("DATABASE_URL"), min_size=1, max_size=10, timeout=5, open=True)
    atexit.register(connections.close)
    return connections


@contextmanager
def work(session_key):
    """(connection, person), or (connection, None) when nobody is signed in with this key.

    The platform's own function looks the session up and gives this transaction the role of the person. After it,
    the rights are gone again.
    """
    with pool().connection() as db:
        with db.cursor(row_factory=namedtuple_row) as cursor:
            person = cursor.execute("select * from app.begin_work(%s)", (session_key,)).fetchone() if session_key else None
        yield db, person

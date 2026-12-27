"""A database of its own for the tests, with 5,000 jobs. It is made at the start and dropped at the end."""

import os
import secrets
import subprocess
import sys
from urllib.parse import urlsplit, urlunsplit

import psycopg
import pytest

from assistant.migrate import migrate
from assistant.settings import ROOT, setting
from jobs.fill import fill
from manuals.load import load

BRANCHES = {1: "louisville", 2: "nashville", 3: "lexington", 4: "evansville", 5: "bowlinggreen"}


def with_database(url, name):
    return urlunsplit(urlsplit(url)._replace(path=f"/{name}"))


@pytest.fixture(scope="session")
def urls():
    admin, web = setting("DATABASE_ADMIN_URL"), setting("DATABASE_URL")
    name = f"assistant_test_{os.getpid()}"
    with psycopg.connect(with_database(admin, "postgres"), autocommit=True) as db:
        db.execute(f"create database {name}")
    admin, web = with_database(admin, name), with_database(web, name)
    try:
        migrate(admin, web, tell=lambda _: None)
        subprocess.run([sys.executable, ROOT / "fieldservice" / "generate.py", "--jobs", "5000"], check=True, capture_output=True,
                       env={**os.environ, "DATABASE_ADMIN_URL": admin, "DEMO_PASSWORD": "only for tests"})
        with psycopg.connect(admin) as db:
            load(db)
            fill(db)
        yield {"admin": admin, "web": web}
    finally:
        with psycopg.connect(with_database(setting("DATABASE_ADMIN_URL"), "postgres"), autocommit=True) as db:
            db.execute(f"drop database {name} with (force)")


@pytest.fixture
def admin(urls):
    """What a test changes with this connection is taken back at its end."""
    with psycopg.connect(urls["admin"]) as db:
        yield db
        db.rollback()


@pytest.fixture(scope="session")
def session_key(urls):
    """Signs somebody in and gives the key, as the platform's sign-in does."""
    def sign_in(email):
        key = secrets.token_hex(32)
        with psycopg.connect(urls["web"]) as db:
            user, _ = db.execute("select * from app.find_login(%s)", (email,)).fetchone()
            db.execute("select app.open_session(%s::bigint, %s, 1, null)", (user, key))
        return key
    return sign_in


@pytest.fixture
def as_person(urls, session_key):
    """A connection with the rights of the person who is signed in, and nothing more."""
    open_ones = []

    def connect(email):
        db = psycopg.connect(urls["web"])
        open_ones.append(db)
        if email:
            db.execute("select * from app.begin_work(%s)", (session_key(email),))
        return db

    yield connect
    for db in open_ones:
        db.close()

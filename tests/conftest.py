"""A database of its own for the tests, with 5,000 jobs. It is made at the start and dropped at the end."""

import os
import secrets
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit, urlunsplit

import httpx
import psycopg
import pytest
import uvicorn

from assistant.migrate import migrate
from assistant.settings import ROOT, setting
from jobs.fill import fill
from jobs.meaning import add_meaning
from manuals.load import load
from tests import stand_in as stand_in_server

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
            add_meaning(db)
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


@pytest.fixture(scope="session")
def stand_in():
    """The server that takes the place of the model. What it was sent is in stand_in.asked."""
    server = stand_in_server.serve()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    stand_in_server.StandIn.address = f"http://127.0.0.1:{server.server_port}"
    yield stand_in_server.StandIn
    server.shutdown()


@pytest.fixture(scope="session")
def site(urls, stand_in):
    """The assistant itself, running with the test database and the stand-in."""
    os.environ |= {"DATABASE_URL": urls["web"], "MODEL_ADDRESS": stand_in.address, "GEMINI_API_KEY": "key-of-the-tests", "SECURE_COOKIE": "no",
                   "QUESTIONS_AN_HOUR": "100000", "QUESTIONS_A_DAY": "100000",
                   "MANUALS_FOLDER": "tests/manuals"}
    from assistant.database import pool
    from assistant.web import app
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}"
    server.should_exit = True
    thread.join(10)
    pool().close()


@pytest.fixture
def visitor(site):
    """A browser without a screen. visitor("technician1.nashville@example.com") is signed in already."""
    open_ones = []

    def make(email=None):
        client = httpx.Client(base_url=site, headers={"origin": site}, timeout=30)
        open_ones.append(client)
        if email:
            assert client.post("/sign-in", data={"email": email, "password": "only for tests"}).headers["location"] == "/"
        return client

    yield make
    for client in open_ones:
        client.close()

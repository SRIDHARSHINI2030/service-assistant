"""Brings the database up to date: first the files of the platform, then those of the assistant.

    python -m assistant.migrate

Each file runs once, in its own transaction, and is written down in ops.migration like the platform does it.
On the client's database the platform's own files are there already, so only the new ones run.
"""

from urllib.parse import unquote, urlsplit

import psycopg
from psycopg import sql

from assistant.settings import ROOT, setting


def migrate(admin_url, web_url, tell=print):
    with psycopg.connect(admin_url, autocommit=True) as db:
        db.execute("create schema if not exists ops")
        db.execute("create table if not exists ops.migration (name text primary key, applied_at timestamptz not null default now())")
        done = {name for (name,) in db.execute("select name from ops.migration")}
        files = [*sorted((ROOT / "fieldservice" / "db").glob("*.sql")), *sorted((ROOT / "db").glob("*.sql"))]
        for path in files:
            if path.name in done:
                continue
            with db.transaction():
                db.execute(path.read_text(encoding="utf-8"))
                db.execute("insert into ops.migration (name) values (%s)", (path.name,))
            tell(f"Applied {path.name}")
        web = urlsplit(web_url)
        db.execute(sql.SQL("alter role {} login password {}").format(sql.Identifier(web.username), sql.Literal(unquote(web.password))))


if __name__ == "__main__":
    migrate(setting("DATABASE_ADMIN_URL"), setting("DATABASE_URL"))

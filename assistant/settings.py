"""Settings come from the environment, or from a file named .env beside this folder."""

import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def _from_file():
    path = ROOT / ".env"
    pairs = (line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines() if "=" in line) if path.exists() else ()
    return {name.strip(): value.strip() for name, value in pairs if not name.lstrip().startswith("#")}


_FILE = _from_file()


def setting(name, default=None):
    value = os.environ.get(name) or _FILE.get(name) or default
    if value is None:
        raise SystemExit(f"{name} is not set. Copy .env.example to .env and fill it in.")
    return value

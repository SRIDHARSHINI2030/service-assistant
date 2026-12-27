"""Draws the picture of a manual page from the original file."""

import io
from functools import lru_cache
from threading import Lock

import pypdfium2

from assistant.settings import ROOT, setting

WIDTH = 1200
_lock = Lock()  # the library that reads the files can do one thing at a time


@lru_cache(maxsize=16)
def _file(number):
    return pypdfium2.PdfDocument(ROOT / setting("MANUALS_FOLDER", "manuals/pdf") / f"{number.replace(' ', '-')}.pdf")


@lru_cache(maxsize=200)
def draw(number, sheet):
    """The page as a WebP picture. Raises FileNotFoundError when the manual was not downloaded."""
    with _lock:
        page = _file(number)[sheet - 1]
        image = page.render(scale=WIDTH / page.get_width(), grayscale=True).to_pil()
    memory = io.BytesIO()
    image.save(memory, "WEBP", quality=70, method=3)
    return memory.getvalue()

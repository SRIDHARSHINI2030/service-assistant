"""Turns text into 384 numbers that stand for its meaning. Runs here, so searching sends nothing out."""

import os
from functools import lru_cache

import numpy

from assistant.settings import ROOT

MODEL = "BAAI/bge-small-en-v1.5"


@lru_cache(maxsize=1)
def _model():
    from fastembed import TextEmbedding  # takes a second to load, so only when it is needed
    return TextEmbedding(MODEL, cache_dir=os.environ.get("MODEL_FOLDER", str(ROOT / "models")), threads=2)


def of_passages(texts):
    return numpy.array(list(_model().embed(texts, batch_size=32)), dtype=numpy.float16)


@lru_cache(maxsize=100)  # a question is looked up in the pages, the jobs and the replies
def of_question(text):
    return next(iter(_model().query_embed([text]))).astype(numpy.float16)


def as_text(vector):
    return "[" + ",".join(f"{value:.5g}" for value in vector) + "]"

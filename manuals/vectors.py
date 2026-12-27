"""Works out the meaning of every passage, once. The result is kept with the code, so that loading is quick.

    python -m manuals.vectors

Run it again after a change to the pages, to assistant/passages.py or to the search model. Loading stops when the
vectors do not belong to the passages. Takes about three minutes on two processor cores.
"""

import csv
import hashlib
import json

import numpy

from assistant import meaning
from assistant.passages import cut
from assistant.settings import ROOT

FOLDER = ROOT / "manuals" / "vectors"


def passages(short):
    text = (ROOT / "manuals" / "pages" / f"{short}.jsonl").read_text(encoding="utf-8")
    return list(cut(map(json.loads, text.splitlines())))


def texts(found):
    return [f"{passage.heading}\n{passage.text}" for passage in found]


def mark(found):
    return hashlib.sha256("\0".join([meaning.MODEL, *texts(found)]).encode()).hexdigest()[:16]


def vectors(short, found):
    numbers = numpy.load(FOLDER / f"{short}.npy")
    if (FOLDER / f"{short}.txt").read_text().strip() != mark(found) or len(numbers) != len(found):
        raise SystemExit(f"The vectors of {short} do not fit its passages. Run python -m manuals.vectors")
    return numbers


if __name__ == "__main__":
    with open(ROOT / "manuals" / "list.csv", encoding="utf-8", newline="") as file:
        for manual in csv.DictReader(file):
            found = passages(manual["short"])
            numpy.save(FOLDER / f"{manual['short']}.npy", meaning.of_passages(texts(found)))
            (FOLDER / f"{manual['short']}.txt").write_text(mark(found) + "\n")
            print(f"{manual['short']:20} {len(found):5} passages", flush=True)

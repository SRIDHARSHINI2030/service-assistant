"""Fetches the manuals named in list.csv into manuals/pdf, one at a time and with a pause.

The website limits downloads by the minute and by the hour, so this takes a few minutes. Files that are
already there are kept. The checksums in checksums.txt show whether a file is the one that was read.
"""

import csv
import hashlib
import pathlib
import time

import httpx

HERE = pathlib.Path(__file__).resolve().parent
PDF = HERE / "pdf"
SITE = "https://www.liberatedmanuals.com/"
PAUSE = 15


def file_name(number):
    return number.replace(" ", "-") + ".pdf"


def checksums():
    lines = (HERE / "checksums.txt").read_text(encoding="utf-8").splitlines()
    return {name: digest for digest, name in (line.split() for line in lines)}


def main():
    PDF.mkdir(exist_ok=True)
    expected = checksums()
    with open(HERE / "list.csv", encoding="utf-8", newline="") as file:
        names = [file_name(row["number"]) for row in csv.DictReader(file)]
    for name in names:
        target = PDF / name
        if not target.exists():
            answer = httpx.get(SITE + name, timeout=120)
            answer.raise_for_status()
            target.write_bytes(answer.content)
            time.sleep(PAUSE)
        same = hashlib.sha256(target.read_bytes()).hexdigest() == expected[name]
        print(f"{name}  {'ok' if same else 'DIFFERENT from the file that was read'}")


if __name__ == "__main__":
    main()

"""Reads the manuals into manuals/pages, one file for each manual and one line for each page.

    python manuals/read.py                 all manuals, about half an hour
    python manuals/read.py ac-9000         one of them

The pages were typeset again before they were published, so most of the text is stored in the file. Figures,
some tables and the WARNING and CAUTION boxes are pictures. These parts are read with Tesseract.

A page has its number in the file (sheet), the number printed on it (label), its size in points, and its
lines from top to bottom: left, top, right, bottom, text, and 1 if the line was read from a picture.
"""

import csv
import itertools
import json
import os
import pathlib
import re
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor
from difflib import SequenceMatcher

import pypdfium2 as pdfium
import pytesseract
from pypdfium2 import raw

HERE = pathlib.Path(__file__).resolve().parent
SCALE = 300 / 72
SIGNS = ("WARNING", "CAUTION", "NOTE")


def stored_words(page, height):
    """The words that are stored as text, with their boxes. Hyphens at the end of a line stay."""
    text = page.get_textpage()
    words, letters, box = [], "", None
    for i in range(text.count_chars()):
        letter = chr(raw.FPDFText_GetUnicode(text.raw, i))
        if letter.isspace() or letter in "\x00\x02\ufffe":
            if letters:
                words.append((*box, letters, 0))
            letters, box = "", None
            continue
        left, bottom, right, top = text.get_charbox(i, loose=True)
        this = (left, height - top, right, height - bottom)
        # A jump inside a word means that a new one has begun.
        if box and (this[0] - box[2] > 6 or abs(this[1] - box[1]) > 6):
            words.append((*box, letters, 0))
            letters, box = "", None
        letters += letter
        box = this if box is None else (min(box[0], this[0]), min(box[1], this[1]), max(box[2], this[2]), max(box[3], this[3]))
    if letters:
        words.append((*box, letters, 0))
    return words


def picture_parts(page, height):
    """Boxes of the pictures on a page. A figure is often stored in slices, which are put together here."""
    boxes = []
    for item in page.get_objects():
        if item.type == raw.FPDF_PAGEOBJ_IMAGE:
            left, bottom, right, top = item.get_bounds()
            boxes.append([left, height - top, right, height - bottom])
    joined = True
    while joined:
        joined = False
        for a in boxes:
            for b in boxes:
                if a is not b and a[0] < b[2] + 3 and b[0] < a[2] + 3 and a[1] < b[3] + 3 and b[1] < a[3] + 3:
                    a[:] = [min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3])]
                    boxes.remove(b)
                    joined = True
                    break
            if joined:
                break
    return [box for box in boxes if box[2] - box[0] > 20 and box[3] - box[1] > 7]


def sign(crop):
    """WARNING, CAUTION or NOTE when the picture is one of these boxes. The frame disturbs, so it is cut away."""
    w, h = crop.size
    for dx, dy in ((0.12, 0.2), (0.0, 0.0), (0.06, 0.12), (0.18, 0.28), (0.25, 0.3)):
        inner = crop.crop((int(w * dx), int(h * dy), int(w * (1 - dx)), int(h * (1 - dy))))
        found = re.sub("[^A-Z]", "", pytesseract.image_to_string(inner, config="--psm 8").upper())
        for word in SIGNS:
            if found and SequenceMatcher(None, found, word).ratio() > 0.75:
                return word
    return None


def picture_words(page, box, picture):
    left, top, right, bottom = box
    crop = picture.crop((int(left * SCALE), int(top * SCALE), int(right * SCALE), int(bottom * SCALE)))
    if right - left < 220 and bottom - top < 75:
        word = sign(crop)
        if word:
            return [(left, top, right, bottom, word, 1)]
    if min(crop.size) < 20:
        return []
    page_like = right - left > 300 and bottom - top > 350
    data = pytesseract.image_to_data(crop, config="--psm 3" if page_like else "--psm 11", output_type=pytesseract.Output.DICT)
    words = []
    for word, sure, x, y, w, h in zip(*(data[key] for key in ("text", "conf", "left", "top", "width", "height"))):
        word = word.strip()
        # Lines and shading of a drawing look like letters. What is short has to be read with certainty.
        if float(sure) >= (60 if len(word) > 3 else 85) and re.search("[A-Za-z0-9]", word):
            words.append((left + x / SCALE, top + y / SCALE, left + (x + w) / SCALE, top + (y + h) / SCALE, word, 1))
    return words


def inside(word, boxes):
    x, y = (word[0] + word[2]) / 2, (word[1] + word[3]) / 2
    return any(b[0] <= x <= b[2] and b[1] <= y <= b[3] for b in boxes)


def to_lines(words):
    """Puts words that stand beside each other into a line. A wide gap, as between columns of a table, becomes " | "."""
    rows = []
    for word in sorted(words, key=lambda w: (w[1] + w[3]) / 2):
        middle = (word[1] + word[3]) / 2
        for row in reversed(rows[-3:]):
            if abs(row["middle"] - middle) < 0.45 * max(6, min(row["height"], word[3] - word[1])):
                row["words"].append(word)
                break
        else:
            rows.append({"middle": middle, "height": word[3] - word[1], "words": [word]})
    lines = []
    for row in rows:
        row["words"].sort()
        text, before = "", None
        for i, word in enumerate(row["words"]):
            if before is not None:
                gap = word[0] - before
                # In one manual the last letter of a line stands a little apart: "performin g".
                torn = gap < 2.95 and (word[4] in ".,;:)" or (len(word[4]) == 1 and i == len(row["words"]) - 1))
                text += " | " if gap > 1.6 * max(8, row["height"]) else "" if torn else " "
            text += word[4]
            before = word[2]
        text = re.sub(r"\s*(?:[.\u2026]\s*){4,}", " | ", text)
        text = re.sub(r"(?:\s*\|\s*)+", " | ", text).strip(" |")
        if text:
            boxes = list(zip(*row["words"]))
            lines.append([min(boxes[0]), min(boxes[1]), max(boxes[2]), max(boxes[3]), text, max(boxes[5])])
    return lines


def gutter(words, width):
    """The empty strip in the middle of a page with two columns of running text, or None."""
    body = [w for w in words if len(w[4]) > 1]
    if len(body) < 120:
        return None
    for x in range(int(width * 0.42), int(width * 0.58), 3):
        crossing = sum(w[0] < x + 5 and w[2] > x - 5 for w in body)
        left = sum(w[2] <= x for w in body)
        if crossing <= 0.02 * len(body) and 0.3 < left / len(body) < 0.7:
            near = [w for w in body if x - 60 < w[2] <= x]
            if len({round(w[1] / 10) for w in near}) > 15:
                return x
    return None


def read_page(job):
    path, index = job
    os.environ["OMP_THREAD_LIMIT"] = "1"
    document = pdfium.PdfDocument(path)
    page = document[index]
    width, height = page.get_size()
    words = stored_words(page, height)
    parts = picture_parts(page, height)
    if parts:
        picture = page.render(scale=SCALE, grayscale=True).to_pil()
        for box in parts:
            new = picture_words(page, box, picture)
            words += [w for w in new if not inside(w, [o for o in words if not o[5]])]
    split = gutter(words, width)
    if split:
        lines = to_lines([w for w in words if w[2] <= split + 5]) + to_lines([w for w in words if w[2] > split + 5])
    else:
        lines = to_lines(words)
    return {"sheet": index + 1, "label": None, "size": [round(width), round(height)],
            "lines": [[*(round(v) for v in line[:4]), line[4], line[5]] for line in lines]}


LABEL = re.compile(r"(?:CHANGE\s*\d+\s*)?((?:Index|[A-Z]|\d{1,2})\s?[-\u2013]\s?\d(?:\s?\d){0,2}(?:\.\s?\d{1,2})?|[ivxl]{1,6}|[a-h])"
                   r"(?:\s*/?\s*\(?.*blank\)?)?(?:\s*CHANGE\s*\d+)?", re.IGNORECASE)


def find_label(page):
    """The number printed under the last line of the page, or at its head in some manuals."""
    lines = sorted(page["lines"], key=lambda line: line[1])
    if not lines:
        return None
    last = lines[-1]
    foot = [line for line in lines[::-1][:3] if line[1] > last[1] - 14 or line[1] > 0.88 * page["size"][1]]
    head = [line for line in lines[:2] if line[3] < 0.1 * page["size"][1]]
    for line in foot + head:
        text = line[4].replace(" | ", " ")
        for piece in (text, *line[4].split(" | ")):
            match = LABEL.fullmatch(piece.strip())
            if match:
                return re.sub(r"\s", "", match[1]).replace("\u2013", "-")
    return None


def fill_labels(pages):
    """A page without a readable number gets it from its neighbor: after 4-11 comes 4-12."""
    for page in pages:
        page["label"] = find_label(page)
    for step, order in ((1, pages), (-1, pages[::-1])):
        for before, page in itertools.pairwise(order):
            if page["label"] is None and before["label"]:
                match = re.fullmatch(r"(\w+-)(\d+)(?:\.\d+)?", before["label"])
                if match and int(match[2]) + step > 0:
                    after = f"{match[1]}{int(match[2]) + step}"
                    if after not in {p["label"] for p in pages}:
                        page["label"] = after


def write(short, pages):
    with open(HERE / "pages" / f"{short}.jsonl", "w", encoding="utf-8", newline="\n") as out:
        out.writelines(json.dumps(page, ensure_ascii=False, separators=(",", ":")) + "\n" for page in pages)


def main(wanted):
    with open(HERE / "list.csv", encoding="utf-8", newline="") as file:
        manuals = [row for row in csv.DictReader(file) if not wanted or row["short"] in wanted]
    with ProcessPoolExecutor() as pool:
        for manual in manuals:
            path = str(HERE / "pdf" / (manual["number"].replace(" ", "-") + ".pdf"))
            count = len(pdfium.PdfDocument(path))
            pages = list(pool.map(read_page, [(path, i) for i in range(count)], chunksize=4))
            fill_labels(pages)
            write(manual["short"], pages)
            letters = [sum(len(line[4]) for line in page["lines"]) for page in pages]
            signs = sum(line[4] == "WARNING" for page in pages for line in page["lines"])
            print(f"{manual['short']}: {count} pages, {statistics.median(letters):.0f} letters in the middle, "
                  f"{signs} warnings, {sum(page['label'] is None for page in pages)} without a page number", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:])

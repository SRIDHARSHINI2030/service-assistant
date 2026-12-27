"""Reads the manuals into manuals/pages, one file for each manual and one line for each page.

    python manuals/read.py                 all manuals, some minutes
    python manuals/read.py ac-9000         one of them

The pages were typeset again before they were published, so most of the text is stored in the file. Figures,
some tables and the WARNING and CAUTION boxes are pictures. These parts are read with Tesseract.

A page has its number in the file (sheet), the number printed on it (label), its size in points, and its text
from top to bottom in pieces: left, top, right, bottom, text, 1 if it was read from a picture, and the number
of the line. A line has more than one piece when it runs through the columns of a table.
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
from PIL import ImageFilter, ImageOps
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


def picture_boxes(page, height):
    """Boxes of the pictures on a page."""
    boxes = []
    for item in page.get_objects():
        if item.type == raw.FPDF_PAGEOBJ_IMAGE:
            left, bottom, right, top = item.get_bounds()
            boxes.append([left, height - top, right, height - bottom])
    return boxes


def join_slices(boxes):
    """A figure is often stored in slices. They are put together, so that a label is not cut in two."""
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


# Where the word stands inside its frame: left, top, right, bottom as shares of the picture, and whether it is
# white on black. The boxes of the eight manuals have four styles, some with a shadow at the right and below.
CUTS = ((0.12, 0.2, 0.88, 0.8, False), (0.08, 0.14, 0.8, 0.7, False), (0, 0, 1, 1, False), (0.03, 0.06, 0.84, 0.76, False),
        (0.06, 0.12, 0.94, 0.88, False), (0.1, 0.2, 0.9, 0.95, False), (0.18, 0.28, 0.82, 0.72, False), (0.3, 0, 1, 1, False),
        (0.26, 0.2, 1, 1, True), (0.32, 0.34, 0.97, 0.9, True), (0.45, 0.3, 0.98, 0.95, True))


def sign(crop):
    """WARNING, CAUTION or NOTE when the picture is one of these boxes. A warning that is missed could hurt somebody,
    so every way is tried before a picture counts as something else."""
    w, h = crop.size
    for thinner in (False, True):
        for left, top, right, bottom, white in CUTS:
            inner = crop.crop((int(w * left), int(h * top), int(w * right), int(h * bottom)))
            inner = ImageOps.expand(ImageOps.invert(inner) if white else inner, 12, 255)
            if thinner:
                inner = inner.filter(ImageFilter.MaxFilter(3))
            found = re.sub("[^A-Z]", "", pytesseract.image_to_string(inner, config="--psm 7").upper())
            for word in SIGNS:
                if found and SequenceMatcher(None, found, word).ratio() > 0.75:
                    return word
    return None


def may_be_sign(box):
    width, height = box[2] - box[0], box[3] - box[1]
    return 35 < width < 220 and 9 < height < 75 and width > 1.3 * height


def cut_out(picture, box):
    return picture.crop(tuple(int(v * SCALE) for v in box))


def picture_words(box, picture):
    left, top, right, bottom = box
    crop = cut_out(picture, box)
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


def is_sign(word):
    return word[5] == 1 and word[4] in SIGNS


def to_lines(words):
    """Puts words that stand beside each other into a line. A wide gap, as between columns of a table, ends a piece.
    Pieces of the same line follow each other and have the same line number."""
    rows = []
    for word in sorted((w for w in words if not is_sign(w)), key=lambda w: (w[1] + w[3]) / 2):
        middle = (word[1] + word[3]) / 2
        for row in reversed(rows[-3:]):
            if abs(row["middle"] - middle) < 0.45 * max(6, min(row["height"], word[3] - word[1])):
                row["words"].append(word)
                break
        else:
            rows.append({"middle": middle, "height": word[3] - word[1], "words": [word]})
    rows += [{"middle": (w[1] + w[3]) / 2, "height": w[3] - w[1], "words": [w]} for w in words if is_sign(w)]
    rows.sort(key=lambda row: row["middle"])

    pieces = []
    for number, row in enumerate(rows):
        row["words"].sort()
        parts = []
        for i, word in enumerate(row["words"]):
            gap = word[0] - row["words"][i - 1][2] if i else 0
            if not i or gap > 1.6 * max(8, row["height"]):
                parts.append([word])
                continue
            # In one manual the last letter of a line stands a little apart: "performin g".
            torn = gap < 2.95 and (word[4] in ".,;:)" or (len(word[4]) == 1 and i == len(row["words"]) - 1))
            parts[-1].append((*word[:4], word[4] if torn else " " + word[4], word[5]))
        for part in parts:
            boxes = list(zip(*part, strict=True))
            # A row of dots, as in a table of contents, separates like a gap.
            for text in re.split(r"\s*(?:[.\u2026]\s*){4,}", "".join(boxes[4])):
                if text.strip(" .|"):
                    pieces.append([min(boxes[0]), min(boxes[1]), max(boxes[2]), max(boxes[3]), text.strip(), max(boxes[5]), number])
    return pieces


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
    boxes = picture_boxes(page, height)
    if boxes:
        picture = page.render(scale=SCALE, grayscale=True).to_pil()
        signs = [(box, sign(cut_out(picture, box))) for box in boxes if may_be_sign(box)]
        words += [(*box, word, 1) for box, word in signs if word]
        for box in join_slices([box for box in boxes if box not in [found for found, word in signs if word]]):
            words += [w for w in picture_words(box, picture) if not inside(w, words)]
    split = gutter(words, width)
    if split:
        first = to_lines([w for w in words if w[2] <= split + 5])
        lines = first + [[*piece[:6], piece[6] + len(first)] for piece in to_lines([w for w in words if w[2] > split + 5])]
    else:
        lines = to_lines(words)
    return {"sheet": index + 1, "label": None, "size": [round(width), round(height)],
            "lines": [[*(round(v) for v in line[:4]), *line[4:]] for line in lines]}


LABEL = re.compile(r"(?:CHANGE\s*\d+\s*)?((?:Index|[A-Z]|\d{1,2})\s?[-\u2013]\s?\d(?:\s?\d){0,2}(?:\.\s?\d{1,2})?|[ivxl]{1,6}|[a-h])"
                   r"(?:\s*/?\s*\(?.*blank\)?)?(?:\s*CHANGE\s*\d+)?", re.IGNORECASE)


def find_label(page):
    """The number printed under the last line of the page, or at its head in some manuals."""
    pieces = sorted(page["lines"], key=lambda piece: piece[1])
    if not pieces:
        return None
    rows = {}
    for piece in pieces:
        rows.setdefault(piece[6], []).append(piece)
    foot = [piece for piece in pieces[::-1][:4] if piece[1] > pieces[-1][1] - 14 or piece[1] > 0.88 * page["size"][1]]
    head = [piece for piece in pieces[:3] if piece[3] < 0.1 * page["size"][1]]
    for piece in foot + head:
        whole = " ".join(other[4] for other in sorted(rows[piece[6]]))
        for text in (whole, piece[4]):
            match = LABEL.fullmatch(text)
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

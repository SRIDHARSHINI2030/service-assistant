"""The warnings of a manual page: the word WARNING, which is often a picture, and the text that belongs to it.

In the manuals the text stands below the sign, without a frame around it in the file. So it has to be told apart from
the next step by its place and by its beginning. When in doubt, too much is taken along rather than too little.
"""

import re
from itertools import groupby

from assistant.search import read

SIGN = re.compile(r"\W*(WARNINGS?|DANGER)\W*")
OTHER_SIGN = re.compile(r"\W*(NOTES?|CAUTIONS?)\W*")
NEXT = re.compile(
    r"(?:step\s*\d+\b.*|\(?\d{1,2}[.)]\s.*|\([a-z\d]{1,2}\s?\).*|[a-z][.)]\s.*|\d{1,2}[-.]\d{1,3}\b.*|table\s+\d.*|figure\s+\d.*|"
    r"\W*(?:removal|installation|inspection|cleaning|repair|test|testing|disassembly|assembly|adjustment|service|replacement|remove|install)\W*)",
    re.IGNORECASE)
FURTHEST = 26         # points to the next line that may still belong to it
FURTHEST_BELOW = 100  # from the sign to its first line
GAP = 24              # between two pieces of a line that belong together. Two columns stand further apart


def rows_of(pieces, middle):
    """[(left, top, right, bottom, text)], one for each line of the column that begins under the sign.

    Some pages have two columns. Pieces of one line that stand close together are joined. Of the joined ones, those
    count that overlap with the column as far as it is known.
    """
    column, rows = None, []
    for _, line in groupby(pieces, key=lambda piece: piece[6]):
        parts = []
        for left, top, right, bottom, text, *_ in sorted(line):
            if parts and left - parts[-1][2] <= GAP:
                before = parts[-1]
                parts[-1] = (before[0], min(before[1], top), max(before[2], right), max(before[3], bottom), f"{before[4]} {text.strip()}")
            else:
                parts.append((left, top, right, bottom, text.strip()))
        if column is None:
            under = [part for part in parts if part[0] - 15 < middle < part[2] + 15]
            if not under:
                continue
            column = [under[0][0], under[0][2]]
        for part in parts:
            shared = min(part[2], column[1]) - max(part[0], column[0])
            if shared > 0.3 * min(part[2] - part[0], column[1] - column[0]):
                column = [min(column[0], part[0]), max(column[1], part[2])]
                rows.append(part)
    return rows


def warnings_on(lines):
    """[(line number, text)] in the order of the page."""
    found = []
    for n, sign in enumerate(lines):
        if not SIGN.fullmatch(sign[4]):
            continue
        rows = rows_of([piece for piece in lines[n + 1:] if piece[3] > sign[1]], (sign[0] + sign[2]) / 2)
        text, left, right, below = [], None, None, sign[3]
        for row in rows:
            words, gap = row[4], row[1] - below
            if SIGN.fullmatch(words) or OTHER_SIGN.fullmatch(words) or gap > (FURTHEST if text else FURTHEST_BELOW):
                break
            if text:
                # Lines in the middle, such as "DEATH" and what follows it, grow to both sides. The next step only to the left.
                further_left, further_right = left - row[0], row[2] - right
                in_the_middle = further_right > 0 and abs(further_left - further_right) < 30
                if NEXT.fullmatch(words) or further_left > 12 and gap > 2 and not in_the_middle:
                    break
            if re.fullmatch(r"\W*\d\W*", words):
                continue  # the raised figure of "kg/cm2"
            text.append(words)
            left, right = min(left or row[0], row[0]), max(right or row[2], row[2])
            below = max(below, row[3])
        found.append((sign[6], tidy(" ".join(text))))
    return found


def tidy(text):
    text = re.sub(r"\s+", " ", text).strip()
    text = re.sub(r"(?<=[a-z])- (?=[a-z])", "", text)
    return re.sub(r"(?:\s+(?:\d{1,2}|[a-e]|\W))+$", "", text)  # numbers from a drawing beside it, and the number of the page


PAGES_BACK = 3


def for_answer(db, used):
    """The warnings that have to stand above an answer: [(page, text)], each text once.

    used: [(page, headings of the parts that the answer rests on)]. All warnings of a page count. In a fault table or a
    description that began on an earlier page, those of its beginning count too, up to three pages back.
    """
    found = []
    for page, headings in used:
        headings = {heading for heading in headings if heading}
        before = read(db, [(page.manual_id, sheet) for sheet in range(page.sheet - PAGES_BACK, page.sheet) if sheet > 0]) if headings else []
        for other in before:
            found += [(other, text) for line, text in warnings_on(other.lines) if heading_at(other, line) in headings]
        found += [(page, text) for _, text in warnings_on(page.lines)]
    seen, result = set(), []
    for page, text in found:
        letters = re.sub(r"\W+", "", text).lower()[:60]
        if letters not in seen:
            seen.add(letters)
            result.append((page, text))
    return result


def heading_at(page, line):
    return next((heading for first, heading in reversed(page.headings) if first <= line), "")


def beginning(text, length=280):
    """(the first sentences, the rest). The rest is empty when the text is short."""
    if len(text) <= length + 80:
        return text, ""
    ends = [match.end() for match in re.finditer(r"[.!?](?=\s)", text[:length]) if match.end() > length / 2]
    end = max(ends, default=text.rfind(" ", 0, length))
    return text[:end].strip(), text[end:].strip()

"""Decides whether an answer may be shown. The model has no say in this.

The model hands over sentences, and with each the source and the exact words it rests on. A source is a manual page or
a past job. Below, "page" means both. A sentence passes when
  1. it names one of the sources that were found for the question,
  2. the words it quotes stand on that page, in the same order,
  3. every number in it stands in the quoted words, with the same unit,
  4. every part name such as K4 or CB2 stands there too,
  5. it does not say the opposite: "open" where the page says "closed", "must not" where the page says "must",
  6. names and words in capitals stand on the page, and most of the other words in the quotes or in the question.
One sentence that fails is enough to hold back the whole answer.

This proves that the words are on the page. It cannot prove that they answer the question.
"""

import re
from dataclasses import dataclass
from statistics import median_low

LEAST_COMMON_WORDS = 0.5
FEWEST_WORDS = 2  # in a quote

FRACTION = r"\d{1,2}/(?:2|4|8|16|32|64)(?![\d/])"  # 208/230 is two numbers
TOKEN = re.compile(rf"\d+(?:,\d{{3}})+(?:\.\d+)?|\d+[\s-]{FRACTION}|(?<![\d/]){FRACTION}|\d*\.\d+|\d+(?:\.\d+)?|[a-z]+(?:'[a-z]+)?|[\u00b0%\u00b1]",
                   re.IGNORECASE)
NUMBER_WITH_UNIT = re.compile(r"\d+(?:[A-Z]|PSIG?|VAC|VDC|HZ|LBS?|KW)")
PART = re.compile(r"\b(?=[A-Z0-9-]*[A-Z])(?=[A-Z0-9-]*\d)[A-Z0-9]+(?:-[A-Z0-9]+)*\b")

UNITS = {
    "degree": "\u00b0 degree degrees deg f fahrenheit c celsius", "pound": "pound pounds lb lbs", "ounce": "ounce ounces oz",
    "psi": "psi psig psia", "volt": "volt volts v vac vdc", "amp": "amp amps ampere amperes a", "hertz": "hertz hz cycle cycles",
    "watt": "watt watts w", "kilowatt": "kilowatt kilowatts kw", "ohm": "ohm ohms", "rpm": "rpm r/min", "btu": "btu btuh btus",
    "inch": "inch inches in", "foot": "foot feet ft", "gallon": "gallon gallons gal", "pint": "pint pints pt", "quart": "quart quarts qt",
    "second": "second seconds sec secs s", "minute": "minute minutes min mins", "hour": "hour hours hr hrs h", "day": "day days",
    "week": "week weeks", "month": "month months", "year": "year years yr yrs", "cfm": "cfm", "percent": "percent %", "phase": "phase phases ph",
    "octane": "octane", "cm": "cm centimeter centimeters", "mm": "mm millimeter millimeters", "kg": "kg kilogram kilograms", "kpa": "kpa", "nm": "nm",
}
UNIT = {word: unit for unit, words in UNITS.items() for word in words.split()}
WORDS_FOR_NUMBERS = {word: str(number) for number, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split())}
WORDS_FOR_NUMBERS |= {"thirty": "30", "forty": "40", "fifty": "50", "sixty": "60", "ninety": "90", "hundred": "100", "half": "1/2", "twice": "2"}

OPPOSITES = [pair.split("/") for pair in (
    "open opens opened/closed close closes", "above over/below under", "clockwise/counterclockwise", "increase increases raise/decrease decreases lower",
    "maximum most/minimum least", "left/right", "high/low", "hot warm/cold cool", "tighten tightens/loosen loosens", "connect/disconnect",
    "start starts/stop stops", "suction/discharge", "inlet/outlet", "supply/return", "horizontal/vertical", "input/output", "internal/external",
    "parallel/series", "ac/dc", "install/remove", "energize energizes energized/deenergize deenergizes deenergized")]
NOT = {"not", "no", "never", "cannot", "don't", "doesn't", "can't", "isn't", "aren't", "without", "nor", "none", "won't", "shouldn't", "mustn't", "neither", "nothing"}
NOT_IN_FRONT = re.compile(r"un(?!it|til|der|ion)|inop|incorr|insuff|incompl|improp")  # undamaged, inoperative
switched_on = re.compile(r"\b(?:turn(?:ed|ing)?|set)\b.{0,30}\bon\b|\bswitch(?:ed)? on\b", re.IGNORECASE).search
SMALL_WORDS = set("""a an the of to in on at by for from with and or but if then than that this these those it its is are be been was were has have had do does
    did as so when while until after before into onto out up down off over under again also only both each every all any some you your we our they
    them there here can may must should will would could which what who how where why i yes about between during more most less least one need needs needed require requires required
    earlier job jobs cause causes caused""".split())


@dataclass
class Checked:
    text: str
    source: object         # the page or the past job it rests on
    marks: list            # boxes on the page: [left, top, right, bottom]
    heading: str           # of the part of the page where they are
    pieces: list           # the numbers of the marked pieces


class Refused(Exception):
    """The answer is not shown. The message says why, for the log and for the owner."""


def value(token):
    """2.80 and 2.8 are the same number, and so are 1,800 and 1800, 1/2 and .5."""
    whole, _, part = token.replace(",", "").replace("-", " ").rpartition(" ")
    if "/" in part:
        above, below = part.split("/")
        return round((float(whole) if whole else 0) + float(above) / float(below), 6) if float(below) else token
    return round(float(part), 6)


def is_number(token):
    return token[0].isdigit() or token[0] == "." and len(token) > 1


def tokens(text):
    text = text.lower().replace("\u2019", "'").replace("\u2018", "'").replace("de-energ", "deenerg").replace("+/-", "\u00b1")
    text = re.sub(r"\s*\u00b0\s*(?=[fc]\b)", " ", text)  # "70\u00b0F" and "70 F" are the same
    text = re.sub(r"(?<=\d),(?=\d{1,2}(?!\d))", ".", text)  # "24,0 inch" is a point that was read wrongly
    return [value(token) if is_number(token) else token for token in TOKEN.findall(text)]


def without_metric(text):
    """The sentence without "(33.04 to 34.45 kg/cm2)". The technicians work in US units, and the raised and small figures
    of the metric values are where the manuals were read wrongly most often."""
    return re.sub(r"\s*\((?=[^()]*\d)[^()]*(?:kg|\bcm|\bmm|\u00b0\s?C|\bC|degrees C|kPa|\bcu m)\b[^()]*\)", "", text)


def stem(word):
    """Enough to see that "shutting" and "shut", "modes" and "mode" belong together."""
    return re.sub(r"([bdglmnprt])\1$", r"\1", re.sub(r"(?<=\w{3})(?:ing|ed|es|s|e|ly)$", "", word))


def content(words):
    return {stem(word) for word in words if isinstance(word, str) and len(word) > 1 and word not in SMALL_WORDS | NOT and word not in UNIT}


def numbers_with_units(all_tokens):
    """[(number, unit or None)]. "208 or 230 volts" and "15 to 25 psig" give the unit to both."""
    found = []
    for n, token in enumerate(all_tokens):
        if isinstance(token, float):
            following, unit = all_tokens[n + 1:n + 6], None
            while following:
                word = following.pop(0)
                if isinstance(word, str) and word in UNIT and not (word in {"in", "a", "s"} and following and isinstance(following[0], str)):
                    unit = UNIT[word]
                    break
                if not isinstance(word, float) and word not in {"or", "to", "and", "\u00b1", "plus", "minus", "through"}:
                    break
            found.append((token, unit))
    return found


def spelled_out(all_tokens):
    """Number words as numbers. "One" counts only before a unit, because of "the right one"."""
    result = []
    for n, token in enumerate(all_tokens):
        following = all_tokens[n + 1] if n + 1 < len(all_tokens) else None
        if token in WORDS_FOR_NUMBERS and (token != "one" or following in UNIT):
            result.append(value(WORDS_FOR_NUMBERS[token]))
        else:
            result.append(token)
    return result


class PageText:
    """The words of a page in reading order. Each word knows the piece of the page it stands in."""

    def __init__(self, lines):
        self.pieces = lines
        self.tokens, self.piece_of = [], []
        for n, piece in enumerate(lines):
            for token in tokens(piece[4]):
                self.tokens.append(token)
                self.piece_of.append(n)

    def places(self, quote, near=None):
        """The pieces in which the quoted words stand, in the same order, or None. If they stand on the page more
        than once, the place closest to the piece "near" is taken.

        In a drawing or in columns, a short label can stand between two lines that belong together: "Is the valve
        set between | FUEL GAGE / INTERNAL TANK or EXTERNAL TANK". Up to two such pieces may be left out, but never
        one with a number or a "not". Otherwise the name of one row could stand beside the value of another. A single
        2 or 3 is the raised figure of "kg/cm2", which slipped into the line above.
        """
        found = None
        for start, token in enumerate(self.tokens):
            if token == quote[0] and (used := self._from(start, quote)):
                if near is None:
                    return sorted(used)
                if found is None or abs(min(used) - near) < abs(min(found) - near):
                    found = used
        return found and sorted(found)

    def _from(self, start, quote):
        used, here, left_out = set(), start, 0
        for word in quote:
            if here < len(self.tokens) and self.tokens[here] != word and used and self.piece_of[here] != self.piece_of[here - 1]:
                piece, there = self.piece_of[here], here
                while there < len(self.tokens) and self.piece_of[there] == piece:
                    there += 1
                between = self.tokens[here:there]
                if between in ([2.0], [3.0]):
                    here = there
                elif left_out < 2 and len(between) <= 4 and not any(isinstance(token, float) or token in NOT for token in between):
                    here, left_out = there, left_out + 1
            if here >= len(self.tokens) or self.tokens[here] != word:
                return None
            used.add(self.piece_of[here])
            here += 1
        return used


def denied_words(text):
    """What stands behind a "not", up to the end of that part of the sentence: "does not [come back by itself], because"."""
    found = set()
    for part in re.split(r"[,;:.]\s|\b(?:because|since|as|so|but|unless|until|when|if)\b", text, flags=re.IGNORECASE):
        words = tokens(part)
        places = [n for n, word in enumerate(words) if word in NOT]
        if places:
            found |= content(words[places[0] + 1:])
    return found


def check_sentence(sentence, sources, question, near=None):
    """near: the piece of the page around which the other sentences stand."""
    if not isinstance(sentence, dict):
        raise Refused("not a sentence with its page and its quotes")
    text, place, quotes = without_metric(str(sentence.get("text") or "")).strip(), sentence.get("source"), sentence.get("quotes") or []
    quotes = quotes if isinstance(quotes, list) else [quotes]
    if not text:
        raise Refused("an empty sentence")
    if not isinstance(place, int) or isinstance(place, bool) or not 1 <= place <= len(sources):
        raise Refused(f"names no source that was found: {text}")
    if not quotes:
        raise Refused(f"rests on nothing: {text}")

    source = sources[place - 1]
    page, marks, quoted = PageText(source.lines), set(), []
    above = tokens(f"{source.title} units {source.unit} page {source.label} section {source.heading}")
    # The model may leave something out in the middle and write "...". Each part has to be there. The longest part is
    # looked up first, and the others near it, because "(See para 4-23.)" can stand on a page several times.
    parts = [part for quote in quotes for part in re.split(r"\.{3,}|\u2026", str(quote))]
    for part in sorted(parts, key=len, reverse=True):
        words = tokens(part)
        if not words:
            continue
        places = page.places(words, near=min(marks, default=near))
        if places is None and any(above[n:n + len(words)] == words for n in range(len(above))):
            continue  # the line that names the unit above the page. True, but it proves nothing
        if places is None:
            raise Refused(f"not on {source.name}: \"{part.strip()}\"")
        marks.update(places)
        quoted += [*words, "|"]
    if sum(word != "|" for word in quoted) < FEWEST_WORDS:
        raise Refused(f"quotes too little: {text}")

    said, there = spelled_out(tokens(text)), spelled_out(quoted)
    parts_there = {name for quote in quotes for name in PART.findall(str(quote).upper())}
    parts_known = parts_there | set(PART.findall(question.upper())) | set(PART.findall(f"{source.unit} {source.number}".upper()))
    parts_said = [name for name in PART.findall(re.sub(r"(?<=\d),(?=\d{3})", "", text)) if not NUMBER_WITH_UNIT.fullmatch(name)]
    for name in parts_said:
        # "thermostat (S1)" may stand in the line above the quoted one. It counts when the page has the two words before it too.
        words = tokens(text[:text.upper().index(name)])[-2:] + tokens(name)
        if name not in parts_known and not (len(words) > 2 and page.places(words)):
            raise Refused(f"{name} is not in the quoted words: {text}")

    parts_said += [name for name in re.findall(r"\b[A-Za-z]{3,}-\d+\b", text) if page.places(tokens(name))]  # Refrigerant-22

    # Numbers that belong to a name, such as the 9,000 in "the 9,000 BTU unit", are checked as names.
    unit_name = {number for number, unit in numbers_with_units(tokens(f"{question} {source.title}")) if unit == "btu"}
    in_names = {number for name in parts_said for number in tokens(name) if isinstance(number, float)}
    numbers_there = numbers_with_units(there)
    for number, unit in numbers_with_units(said):
        if number in in_names or (unit == "btu" and number in unit_name):
            continue
        units = [other for there_number, other in numbers_there if there_number == number]
        if not units:
            raise Refused(f"{number:g} is not in the quoted words: {text}")
        # A table often has the unit in the heading of the column, so a bare number needs it elsewhere on the page.
        in_heading = None in units and any(UNIT.get(word) == unit for word in page.tokens if isinstance(word, str))
        if unit and unit not in units and not in_heading:
            raise Refused(f"{number:g} {unit} is not in the quoted words: {text}")

    said_words, words_there = {w for w in said if isinstance(w, str)}, {w for w in there if isinstance(w, str)}
    asked = {word for word in tokens(question) if isinstance(word, str)}
    for one, other in ((a.split(), b.split()) for a, b in OPPOSITES):
        for this, that in ((set(one), set(other)), (set(other), set(one))):
            if said_words & this and not said_words & that and words_there & that and not words_there & this:
                raise Refused(f"the page says \"{min(words_there & that)}\": {text}")
    if switched_on(text) and "off" in words_there and "on" not in words_there:
        raise Refused(f"the page says \"off\": {text}")
    if "off" in said_words and "off" not in page.tokens:
        raise Refused(f"the page does not say \"off\": {text}")
    # A name, or a word in capitals, has to stand in the source itself. That it stands in the question is not enough:
    # "What did Nashville do?" must not be answered with a job of Louisville, as if it were one of Nashville.
    known_names = {*(word for word in page.tokens if isinstance(word, str)), *above}
    for name in re.findall(r"(?<=[\w,;:)\"'] )[A-Z][A-Za-z]{2,}\b", text):
        if name.lower() not in known_names | SMALL_WORDS | UNIT.keys():
            raise Refused(f"{name} does not stand on {source.name}: {text}")
    if said_words & NOT and not words_there & NOT and not any(NOT_IN_FRONT.match(word) for word in words_there):
        # "It does not come back by itself" answers the question. "It must not be reset by hand" turns the page around.
        denied = denied_words(text)
        if denied and len(denied & content(there)) / len(denied) >= LEAST_COMMON_WORDS:
            raise Refused(f"the page does not say \"not\": {text}")
    own = content(said)
    for quote in quotes:
        words = tokens(str(quote))
        denied = NOT.intersection(word for word in words if isinstance(word, str))
        if denied and not said_words & NOT and own and len(own & content(words)) / len(own) > LEAST_COMMON_WORDS:
            raise Refused(f"the page says \"{min(denied)}\": {text}")

    unknown = own - content(there) - content(asked) - content(tokens(f"{source.heading} {source.title}"))
    if len(unknown) > 1 and len(unknown) / len(own) > 1 - LEAST_COMMON_WORDS:
        raise Refused(f"says something else than the page: {text}")
    first = page.pieces[min(marks)][6]
    heading = next((heading for line, heading in reversed(source.headings) if line <= first), "")
    return Checked(text, source, [page.pieces[n][:4] for n in sorted(marks)], heading, sorted(marks))


def check(answer, sources, question):
    """The checked sentences. Raises Refused when a single one fails."""
    sentences = answer.get("sentences") or []
    if not sentences:
        raise Refused("no sentence")
    checked = [check_sentence(sentence, sources, question) for sentence in sentences]
    # In a fault table the same step often stands under two faults. It is marked where the rest of the answer stands.
    for n, sentence in enumerate(sentences):
        others = [piece for m, one in enumerate(checked) if m != n and one.source is checked[n].source for piece in one.pieces]
        if others:
            checked[n] = check_sentence(sentence, sources, question, near=median_low(others))
    return checked

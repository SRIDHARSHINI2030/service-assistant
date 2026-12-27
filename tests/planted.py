"""Right answers, and the same answers with mistakes planted in them.

    python -m tests.planted                                       the mistakes below, and what the check said
    python -m tests.planted open_gemini-3.5-flash-lite_3          50 mistakes in answers that the model gave

50 mistakes were written by hand, in planted_mistakes.jsonl. More are made by a rule: every number in every right
sentence is changed in four ways, and every sentence is moved to each of the other pages that the search found.
"""

import csv
import json
import random
import re
import sys

import psycopg

from assistant.check import PageText, Refused, check, check_sentence, tokens, without_metric
from assistant.search import find, read
from assistant.settings import ROOT, setting
from questions.run import replies_in, rows_of

NUMBER = r"(?<![\w.,/-])\d[\d,]*(?:\.\d+)?(?![\w/-])"


def lines(name):
    return [json.loads(line) for line in (ROOT / "tests" / name).read_text(encoding="utf-8").splitlines()]


def questions():
    with open(ROOT / "questions" / "open.csv", encoding="utf-8", newline="") as file:
        return {row["id"]: row for row in csv.DictReader(file)}


class Answers:
    """The right answers together with the pages that the search finds for their questions."""

    def __init__(self, db):
        self.questions = questions()
        self.right = {answer["question"]: answer["sentences"] for answer in lines("right_answers.jsonl")}
        self.ids = dict(db.execute("select short, id from assist.manual").fetchall())
        self.found = {key: find(db, self.questions[key]["question"]) for key in self.right}
        self.db = db

    def pages(self, key, label):
        """The found pages, and the place of the page with this number. It is added when the search did not find it."""
        found, manual = self.found[key], self.ids[self.questions[key]["about"]]
        for place, page in enumerate(found, 1):
            if (page.manual_id, page.label) == (manual, label):
                return found, place
        sheet = self.db.execute("select sheet from assist.page where manual_id = %s and label = %s", (manual, label)).fetchone()[0]
        return [*found, *read(self.db, [(manual, sheet)])], len(found) + 1

    def says(self, key, sentence):
        """None when the sentence passes, or the reason why it does not."""
        pages, place = self.pages(key, sentence["page"]) if sentence["page"] else (self.found[key], None)
        try:
            check_sentence({**sentence, "source": place}, pages, self.questions[key]["question"])
        except Refused as reason:
            return str(reason)
        return None

    def by_hand(self):
        for mistake in lines("planted_mistakes.jsonl"):
            sentence = self.right[mistake["question"]][mistake["sentence"] - 1]
            changed = sentence | {name: mistake[name] for name in ("text", "page", "quotes") if name in mistake}
            yield mistake["kind"], mistake["question"], changed, self.says(mistake["question"], changed)

    def changed_numbers(self):
        for key, sentences in self.right.items():
            for sentence in sentences:
                text = sentence["text"]
                for match in re.finditer(NUMBER, text):
                    number = float(match[0].replace(",", ""))
                    for other in (number + 1, number * 10, number / 10, number * 2):
                        changed = sentence | {"text": f"{text[:match.start()]}{other:g}{text[match.end():]}"}
                        yield key, changed, self.says(key, changed)

    def other_pages(self):
        """Only pages that do not hold the quoted words too. Some sentences stand in a manual twice."""
        for key, sentences in self.right.items():
            for sentence in sentences:
                for page in self.found[key]:
                    text = PageText(page.lines)
                    parts = [tokens(part) for quote in sentence["quotes"] for part in quote.split("...")]
                    if not all(text.places(part) for part in parts if part):
                        yield key, page.label, self.says(key, sentence | {"page": page.label})


def in_answers_of_the_model(db, name, seed=20261227):
    """50 answers of the model that pass the check, each with one mistake planted by chance.

    The new numbers are not just any numbers. They stand on the same page, like the value of the next row.
    """
    chance, asked = random.Random(seed), {row["id"]: row for row in rows_of(name.split("_")[0])}
    passed = []
    for key, (reply, pages) in replies_in(db, ROOT / "questions" / "runs" / f"{name}.jsonl").items():
        question, sentences = asked[key]["question"], reply["answer"].get("sentences")
        for one in sentences or []:
            one["text"] = without_metric(one["text"])  # a mistake in what is left out anyway would be no mistake
        if sentences and not refusal(reply["answer"], pages, question):
            passed.append((key, question, pages, sentences))
    print(f"Answers of the model that pass the check: {len(passed)}\n")
    caught = 0
    for n in range(50):
        kind = ("another number of the page", "a wrong page", "a sentence without a source", "a sentence of another answer")[n % 4]
        while True:
            key, question, pages, sentences = chance.choice(passed)
            place = chance.randrange(len(sentences))
            one = sentences[place]
            if kind == "another number of the page":
                numbers = list(re.finditer(NUMBER, one["text"]))
                others = [f"{other:g}" for other in PageText(pages[one["source"] - 1].lines).tokens if isinstance(other, float)]
                others = [other for other in others if other not in re.sub(r"(?<=\d),(?=\d{3})", "", " ".join([one["text"], *one["quotes"]]))]
                if not numbers or not others:
                    continue
                match = chance.choice(numbers)
                changed = one | {"text": one["text"][:match.start()] + chance.choice(others) + one["text"][match.end():]}
            elif kind == "a wrong page":
                changed = one | {"source": chance.choice([other for other in range(1, len(pages) + 1) if other != one["source"]])}
            else:
                foreign = chance.choice([other for other in passed if other[0] != key])[3][0]
                changed = {"text": foreign["text"], "source": one["source"], "quotes": [] if "without" in kind else one["quotes"]}
            break
        why = refusal({"sentences": [*sentences[:place], changed, *sentences[place + 1:]]}, pages, question)
        caught += bool(why)
        print(f"{n + 1:2} {key} {kind:28} {'caught' if why else 'NOT CAUGHT'}: {changed['text']}\n        {why or ''}")
    print(f"\nCaught: {caught} of 50")


def refusal(answer, pages, question):
    try:
        check(answer, pages, question)
    except Refused as reason:
        return str(reason)
    return None


def main():
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as db:
        answers = Answers(db)
        right = [(key, one, answers.says(key, one)) for key, sentences in answers.right.items() for one in sentences]
        print(f"{len(answers.right)} right answers with {len(right)} sentences, held back by mistake: {sum(bool(why) for *_, why in right)}")
        by_hand = list(answers.by_hand())
        print(f"\nMistakes written by hand: {len(by_hand)}, caught: {sum(bool(why) for *_, why in by_hand)}")
        for kind, key, sentence, why in by_hand:
            print(f"  {kind:28} {key}  {why or 'NOT CAUGHT: ' + sentence['text']}")
        for what, made in (("Every number changed in four ways", answers.changed_numbers()), ("Every sentence moved to the other pages found", answers.other_pages())):
            made = list(made)
            print(f"\n{what}: {len(made)}, caught: {sum(bool(why) for *_, why in made)}")
            for key, changed, why in made:
                if not why:
                    print(f"  NOT CAUGHT {key} {changed if isinstance(changed, str) else changed['text']}")


if __name__ == "__main__":
    if len(sys.argv) > 1:
        with psycopg.connect(setting("DATABASE_ADMIN_URL")) as connection:
            in_answers_of_the_model(connection, sys.argv[1])
    else:
        main()

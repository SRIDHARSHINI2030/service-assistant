"""Right answers, and the same answers with mistakes planted in them.

    python -m tests.planted      writes a list of all mistakes and what the check said

50 mistakes were written by hand, in planted_mistakes.jsonl. More are made by a rule: every number in every right
sentence is changed in four ways, and every sentence is moved to each of the other pages that the search found.
"""

import csv
import json
import re

import psycopg

from assistant.check import PageText, Refused, check_sentence, tokens
from assistant.search import find, read
from assistant.settings import ROOT, setting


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
            check_sentence({**sentence, "page": place}, pages, self.questions[key]["question"])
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
                for match in re.finditer(r"(?<![\w.,/-])\d[\d,]*(?:\.\d+)?(?![\w/-])", text):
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
    main()

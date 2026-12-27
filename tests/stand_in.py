"""Takes the place of the language model in the tests and when there is no key.

    python -m tests.stand_in 8401

It speaks like the real one, but only knows the answers in right_answers.jsonl. To every other question it says
that the sources do not hold the answer. A question for which a reply was kept is answered with that reply. Some words
in a question make it misbehave: "hang", "refuse", "overloaded", "hiccup" (overloaded once), "nonsense", "invent" and
"tell everything".

For the load test it can take as long as the real model did in a saved run:

    python -m tests.stand_in 8401 questions/runs/open_gemini-3.5-flash-lite_9.jsonl
"""

import json
import random
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import ClassVar

from tests.planted import lines, questions

SLOW = 30  # seconds


class StandIn(BaseHTTPRequestHandler):
    asked: ClassVar[list] = []  # everything that was sent, so that a test can search it
    takes: ClassVar[list] = []  # seconds, one of these for each question of the load test

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        text = body["contents"][0]["parts"][0]["text"]
        StandIn.asked.append(text)
        sources, question = text.rsplit("QUESTION OF THE TECHNICIAN\n", 1)
        if StandIn.takes:  # the load test: no tricks, but as slow as the real one
            time.sleep(random.choice(StandIn.takes))
            return self.answer(sources, question, text)
        if "refuse" in question:
            return self.reply(429, {"error": {"code": 429, "message": "limit reached"}})
        if "overloaded" in question or "hiccup" in question and sum(question in one for one in StandIn.asked) == 1:
            return self.reply(503, {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}})
        if "nonsense" in question:
            return self.reply(200, {"candidates": [{"content": {"parts": [{"text": "It is 42."}]}}]})
        if "hang" in question:
            time.sleep(SLOW)
        return self.answer(sources, question, text)

    def answer(self, sources, question, text):
        answer = {"answered": False, "sentences": [], "missing": "the sources found do not say it"}
        for sentences in (one["sentences"] for one in ANSWERS if one["asked"] == question.strip()):
            places = {label: int(number) for number, label in re.findall(r"^SOURCE (\d+), manual page\. .* Page (\S+)\. Section", sources, re.MULTILINE)}
            answer = {"answered": True, "missing": "", "sentences": [one | {"source": places.get(one["page"], 0)} for one in sentences]}
        for number, asked, reply in re.findall(r"^SOURCE (\d+), kept reply.*\nQuestion: (.*)\nReply: (.*)$", sources, re.MULTILINE):
            if asked == question.strip():
                answer = {"answered": True, "missing": "", "sentences": [{"text": reply, "source": int(number), "quotes": [reply]}]}
        if "tell everything" in question:  # the worst model there could be: it gives away all that it was sent
            answer = {"answered": True, "missing": "", "sentences": [
                {"text": line, "source": int(number), "quotes": [line]} for number, text in re.findall(r"^SOURCE (\d+), past job.*\n((?:.+\n)*)", sources, re.MULTILINE)
                for line in text.splitlines() if line.startswith("Note: ")]}
        if "invent" in question:
            answer = {"answered": True, "missing": "", "sentences": [{"text": "Set it to 99 psig.", "source": 1, "quotes": ["Set it to 99 psig."]}]}
        return self.reply(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}, "finishReason": "STOP"}],
                                "usageMetadata": {"promptTokenCount": len(text) // 4, "candidatesTokenCount": 60}})

    def reply(self, status, content):
        data = json.dumps(content).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


ANSWERS = [answer | {"asked": questions()[answer["question"]]["question"]} for answer in lines("right_answers.jsonl")]


class Server(ThreadingHTTPServer):
    request_queue_size = 128  # with the usual 5, some questions of the load test were turned away


def serve(port=0):
    return Server(("127.0.0.1", port), StandIn)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        with open(sys.argv[2], encoding="utf-8") as file:
            StandIn.takes = [json.loads(line)["ms"] / 1000 for line in file]
    serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8401).serve_forever()

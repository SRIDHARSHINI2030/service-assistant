"""All 60 technicians ask at the same time, on the full data.

    python -m tests.stand_in 8401 questions/runs/open_gemini-3.5-flash-lite_9.jsonl
    MODEL_ADDRESS=http://127.0.0.1:8401 SECURE_COOKIE=no QUESTIONS_AN_HOUR=100000 QUESTIONS_A_DAY=100000 uvicorn assistant.web:app --port 8400 --timeout-keep-alive 75
    locust -f load/locustfile.py --headless --host http://localhost:8400 -u 66 -r 1 -t 6m --reset-stats --only-summary

The stand-in takes as long as the real model did in that run. The password of the made-up staff is read from
DEMO_PASSWORD. People sign in one per second, and the counting starts when all of them are in.

Each technician asks every PAUSE seconds (20), waits for the answer, opens every second page that it names, and
presses a button. Five lead technicians look at their open questions and are told every five seconds how many
there are. The owner watches the overview. The brief expects 24 questions a day; here it is three every second.

The time of the search is measured by the assistant itself and stored with the question:

    python -m load.times
"""

import csv
import os
import random
import re
from pathlib import Path

import requests
from locust import HttpUser, constant_pacing, events, task

PAUSE = float(os.environ.get("PAUSE", "20"))
PASSWORD = os.environ["DEMO_PASSWORD"]
STAFF = {"louisville": 16, "nashville": 15, "lexington": 12, "evansville": 9, "bowlinggreen": 8}
UNITS = ("Hallmere H3|Hallmere H2|9,000 BTU unit|18,000 BTU unit|24,000 BTU unit|36,000 BTU unit|F9000H|AH-54|UH-68|H82|H120|MOAC|unit").split("|")
FAULTS = ("runs but does not cool|makes a loud noise|leaks water|has ice on the coil|does not start|trips the breaker|smells of oil|"
          "blows warm air|starts and stops all the time|has a flame that goes out|shows no pressure|hums, but the fan stands still").split("|")
FORMS = ("What can be wrong when the {unit} {fault}?|Have we had a {unit} here that {fault}?|The {unit} {fault}. What do I check first?|"
         "Customer says the {unit} {fault}, since yesterday, after a storm. Any past job like that?").split("|")
with open(Path(__file__).parent.parent / "questions" / "open.csv", encoding="utf-8", newline="") as file:
    OPEN = [row["question"] for row in csv.DictReader(file)]

technicians = [f"technician{n}.{branch}" for branch, count in STAFF.items() for n in range(1, count + 1)]
given = {"technician": 0, "lead": 0}


@events.test_start.add_listener
def name_the_leads(environment, **_):
    """The owner names a lead technician for each branch: the one with the first account."""
    owner = requests.Session()
    owner.headers["Origin"] = environment.host
    owner.post(f"{environment.host}/sign-in", data={"email": "owner@example.com", "password": PASSWORD}).raise_for_status()
    for form in owner.get(f"{environment.host}/leads").text.split("<form")[1:]:
        if branch := re.search(r'name="branch" value="(\d+)"', form):
            person = min(map(int, re.findall(r'<option value="(\d+)"', form)))
            owner.post(f"{environment.host}/leads", data={"branch": branch[1], "person": person}).raise_for_status()


class Staff(HttpUser):
    abstract = True

    def sign_in(self, name):
        # The website refuses forms without the address of the page they come from.
        self.client.headers["Origin"] = self.host
        with self.client.post("/sign-in", data={"email": f"{name}@example.com", "password": PASSWORD}, name="sign in", catch_response=True) as answer:
            if 'name="password"' in answer.text:
                answer.failure("not signed in")


class Technician(Staff):
    fixed_count = len(technicians)
    wait_time = constant_pacing(PAUSE)

    def on_start(self):
        self.sign_in(technicians[given["technician"] % len(technicians)])
        given["technician"] += 1

    @task
    def ask(self):
        question = random.choice(OPEN) if random.random() < 0.5 else random.choice(FORMS).format(unit=random.choice(UNITS), fault=random.choice(FAULTS))
        with self.client.post("/ask", data={"question": question}, name="ask, until the pages are there", catch_response=True) as answer:
            if not (found := re.search(r"/questions/(\d+)$", answer.url)):
                return answer.failure("no question page")
        number = found[1]
        with self.client.post(f"/questions/{number}/answer", headers={"Accept": "text/x-part"}, name="answer, with the time of the model",
                              catch_response=True) as answer:
            if 'class="result' not in answer.text:
                answer.failure("no result")
        for address in re.findall(r'href="(/manuals/[^"]+)"', answer.text)[:1]:
            if random.random() < 0.5:
                self.client.get(address.replace("&amp;", "&"), name="page of a manual")
                self.client.get(re.sub(r"^/manuals/([^/]+/\d+).*", r"/picture/\1", address), name="picture of a page")
        if "It helped" in answer.text and random.random() < 0.3:
            self.client.post(f"/questions/{number}/{random.choice(['helped', 'helped', 'helped', 'wrong'])}", name="helped or wrong")


class Lead(Staff):
    fixed_count = len(STAFF)
    wait_time = constant_pacing(5)

    def on_start(self):
        self.sign_in(f"technician1.{list(STAFF)[given['lead'] % len(STAFF)]}")
        given["lead"] += 1

    @task(10)
    def look(self):
        self.client.get("/waiting", name="how many wait")

    @task(1)
    def open_ones(self):
        self.client.get("/to-answer", name="questions to answer")


class Owner(Staff):
    fixed_count = 1
    wait_time = constant_pacing(10)

    def on_start(self):
        self.sign_in("owner")

    @task
    def look(self):
        self.client.get("/overview", name="owner's overview")

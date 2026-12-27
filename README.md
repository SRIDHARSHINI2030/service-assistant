# Service assistant

An assistant for the technicians of a heating and cooling company. A technician asks a question on the phone. The assistant looks it up in the equipment manuals and in the past jobs of the technician's own branch, and answers with the page it used. When the sources do not hold the answer, it says so and passes the question to a person.

Self-directed work to a simulated client brief. Tamberwick Heating and Cooling is a made-up company, and all jobs and people are generated. The manuals are real.

![Three phone screens: an answer with its source, the page of the manual with the passage marked, and a question the assistant does not know](docs/pictures/phones.png)

Left: the answer and where it comes from. Middle: the page of the manual, with the passage marked. Right: no source has the answer, so the assistant says so, and a colleague gets the question.

## State

All five milestones are built. What works:

- A technician asks on the phone and gets an answer from the manuals, the past jobs of their own branch and kept replies. Every sentence was checked against its source, and one press opens the picture of the page with the passage marked.
- If a page that was used carries a WARNING, the warning stands above the answer.
- What the assistant does not know goes to the lead technician of the branch. The reply appears on the phone by itself, and a reply that is kept is used for the next question.
- When the model is down, slow or over its limit, the pages that were found and the reason are there within five seconds.
- The owner sees for each branch what was asked, answered, passed on and marked as wrong, what it cost, and which units have no manual.

## The final test

100 questions with their right facts were written and saved before the assistant existed. They were asked once, at the end, on December 27, 2026, and nothing was adjusted afterwards.

| | Result | Target |
|---|---|---|
| Handled right: a right answer, or "I do not know" where the sources have none | 86 of 100 | 80 |
| A wrong answer | 2 | at most 3 |
| Says that it does not know, 20 questions without an answer | 20 | 19 |
| Right page in first place, 70 questions with an answer in a manual | 49 % | better than keyword search, 21 % |
| Whole answer, 95 of 100 under | 7.4 s | 10 s |
| Search with 250,000 past jobs and 60 technicians at once, 95 of 100 under | 105 ms | 300 ms |
| Cost of one answer at list price | $0.0029 | $0.01 |

The program marks an answer as right when it holds all the facts and names a right page. That gave 81. The other 19 were read one by one, and the reason for each is in `questions/runs/closed_read.csv`: 5 more were right, 1 was incomplete, 2 were wrong, and 11 times it said that it does not know although a manual says it. In 6 of these 11 the answer was right and the check held it back.

The two wrong ones show what the check cannot do. In C013 the numbers for the discharge pressure were given as the suction pressure, because in that table each name stands under its number, and the model took the number below the name. In C083 the answer goes straight to the compressor, and the page that checks relay K6 and motor starter K3 first was not found.

## How an answer comes about

1. Names, streets, phone numbers and email addresses of customers are taken out of the question.
2. The question is looked up in two ways, by words and by meaning: in the manuals, and in the past jobs and kept replies that the person may see. The ten best pages, the ten best jobs and three replies are taken. If the question names a unit, only that unit is searched. All of this runs in the project's own database and on its own computer.
3. The model gets the question and these sources, nothing else. It has no tools. It returns sentences, and with each sentence the source and the exact words it rests on.
4. The program looks for these words in the stored source. Every number has to stand in them with the same unit, every name and part name in the source, and a sentence must not say the opposite. If one sentence fails, the whole answer is held back and the technician reads "I do not know" with the closest pages, and the question goes to the lead technician.

The check proves that the words are in the source. It cannot prove that they answer the question.

## Why a job of another branch cannot come out

The search for past jobs runs in the database with the rights of the person who asks. The row rule of the table lets a technician see only their own branch, so the program that builds the question for the model never holds a job of another branch. Neither the wording of a question nor the model can change that. `tests/attempts.py` makes 250 attempts, and the same attempts succeed when the rule is taken out.

## Run it

You need Python 3.13 and PostgreSQL 18 with the extension pgvector 1.0.0. With Docker, this starts such a database:

```
docker run -d --name service-db -p 5433:5432 -e POSTGRES_PASSWORD=change-me -e POSTGRES_DB=service pgvector/pgvector:1.0.0-pg18
```

Then:

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt        (macOS and Linux: .venv/bin/pip)
copy .env.example .env                               (macOS and Linux: cp .env.example .env)
```

Put your passwords and the key for the model into `.env`, and fill the database:

```
.venv\Scripts\python -m assistant.migrate            the tables
.venv\Scripts\python -m manuals.load                 2,452 pages of eight manuals
.venv\Scripts\python fieldservice/generate.py --jobs 5000
.venv\Scripts\python -m jobs.fill                    units, notes and past jobs
.venv\Scripts\python -m jobs.meaning                 the numbers for the search by meaning, half a minute
```

A job that is finished later is found by its words at once, and by its meaning after the next `python -m jobs.meaning`. Let that run every few minutes.

Leave out `--jobs 5000` to get the full 250,000 jobs. The data script prints the accounts and their password.

The pictures of the pages are drawn from the original files, 22 MB in all. `.venv\Scripts\python -m manuals.fetch` downloads them one at a time and compares each with its checksum.

To see the pages with something in them, `.venv\Scripts\python -m questions.demo` puts 50 questions of the last four weeks into the database and names a lead technician for every branch. The answers are real ones of the model, who asked and the replies are made up. Leave it out where real people work. There, the owner names the lead technicians on the page "Lead technicians".

Then start the assistant and open http://localhost:8400:

```
.venv\Scripts\uvicorn assistant.web:app --port 8400 --timeout-keep-alive 75
```

On your own computer, without https, `.env` also needs `SECURE_COOKIE=no`. The first question takes a few seconds longer, because the search model (70 MB) is downloaded once.

Without a key, `python -m tests.stand_in` takes the place of the model. With `MODEL_ADDRESS=http://127.0.0.1:8401` in `.env`, it answers 31 of the open questions and says "I do not know" to all others.

## Tests

```
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\playwright install chromium-headless-shell
.venv\Scripts\pytest
```

The tests make a database of their own beside yours and delete it afterwards. They use the stand-in, so they need no key. Among other things they prove that

- 31 right answers pass the check, and 50 mistakes planted in them by hand are all caught, as are all changed numbers and wrong pages made by a rule,
- 250 attempts to reach past jobs of another branch bring nothing to the model and nothing into an answer, even when the model gives away all that it was sent, and that the same attempts succeed without the row rule,
- every one of the 702 warning signs in the manuals stands above an answer that uses its page,
- a technician reaches no question of another person, only the lead technician of a branch sees and answers its open questions, and a kept reply never leaves the branch,
- the pages and the reason are there within five seconds when the model refuses, hangs, is overloaded or sends nonsense,
- the figures of the owner agree with a separate sum over all stored questions, also around midnight in two time zones,
- odd input, large forms, addresses of others and too many questions break nothing and show nothing (`tests/test_attacks.py`),
- no name, street or phone number of a customer is sent to the model, and nothing about the person who asks,
- the whole path works in a browser 360 pixels wide, by keyboard and without scripts,
- 19 pages and states, each at 360 and 1,100 pixels, are not wider than the screen, pass the automatic check for WCAG 2.2 AA, and are reached completely with the Tab key.

Load test, with Locust in an environment of its own:

```
pip install -r load/requirements.txt
```

`load/locustfile.py` says how to start it. 60 technicians ask three questions every second for six minutes, five lead technicians and the owner have their pages open, and the stand-in takes as long as the real model did. On 2 processor cores and 8 GB of memory, which the database, the assistant and the load test shared, none of 3,007 requests failed. With twelve questions every second, 95 of 100 searches took less than 148 ms.

Measurements:

```
.venv\Scripts\python -m questions.keywords          plain keyword search, the yardstick
.venv\Scripts\python -m questions.pages             the search of the assistant
.venv\Scripts\python -m tests.planted               every planted mistake and what the check says to it
.venv\Scripts\python -m tests.attempts              the 250 attempts, one by one
.venv\Scripts\python -m questions.run open --run 10  asks the model the 50 open questions and marks the answers
.venv\Scripts\python -m tests.orders 3              sends the model 40 hidden orders
```

## How it is laid out

- `manuals/`: which manuals, how they are read, the text of every page, and the numbers for the search by meaning
- `questions/`: the 150 questions, how they were made, and the measurements
- `jobs/`: units and notes for the past jobs, and 45 special jobs by which a leak between branches would show
- `fieldservice/`: database and data script of the field service platform, unchanged
- `db/`: what the assistant adds to that database
- `assistant/`: the service. `web.py` has the pages, `questions.py` the path of a question, `search.py` the search, `model.py` the model, `check.py` the check, `warnings.py` the warnings and `overview.py` the owner's figures
- `tests/`: the tests, the right answers, the planted mistakes and the stand-in for the model
- `load/`: the load test
- `docs/`: [the decisions and their reasons](docs/decisions.md) and [the security check](docs/security.md)

## Limits

- The free version of the model answers 500 questions a day (seen on 27 December 2026).
- A past job is missed when the technician and the note use entirely different words, such as "block of frost" and "iced up".
- The text of a warning is told apart from the next step by its place on the page. In a few flow charts a line too much is taken along, for example "Is there adequate fuel in tank?".
- Names of people who are not customers, such as a neighbor, are not recognized in a question or a note.
- Numbers inside drawings and wiring diagrams are only read in part. The text around them, tables and warnings are complete on the 30 pages that were compared by eye.
- The check holds back right answers now and then, 6 of 100 in the final test. It stumbles over "no" and "not" in brackets or conditions, and over tables where the unit does not stand beside the number.
- For 4 of the 70 closed questions with an answer in a manual, the right page was not among the ten that the model gets.
- The questions, the right facts and the marking come from the same side as the assistant. They were saved before it was built, and every answer can be looked up, but nobody from outside has repeated the test.
- The name of the job's own customer is taken out of a note, with street, phone number and email address. Names of other people in a note are not recognized.

# Service assistant

An assistant for the technicians of a heating and cooling company. A technician asks a question on the phone. The assistant looks it up in the equipment manuals and in past jobs of the own branch, and answers with the page it used. When the sources do not hold the answer, it says so and passes the question to a person.

Self-directed work to a simulated client brief. Tamberwick Heating and Cooling is a made-up company, and all jobs and people are generated. The manuals are real.

## State

Milestone 4 of 5 is built. What works:

- A technician asks on the phone and gets an answer from the manuals, the past jobs of the own branch and kept replies. Every sentence was checked against its source, and one press opens the picture of the page with the passage marked.
- If a page that was used carries a WARNING, the warning stands above the answer.
- What the assistant does not know goes to the lead technician of the branch. The reply appears on the phone by itself, and a reply that is kept is used for the next question.
- When the model is down, slow or over its limit, the pages that were found and the reason are there within five seconds.
- The owner sees for each branch what was asked, answered, passed on and marked as wrong, what it cost, and which units have no manual.

The final test on the 100 closed questions, the load test and the handover come next.

On the 50 open questions, 47 or 48 are handled right with the present settings, in three runs. These questions were used for adjusting, so the figure that counts is the one for the closed questions, at the end.

## How an answer comes about

1. Names, streets, phone numbers and email addresses of customers are taken out of the question.
2. The question is looked up in two ways, by words and by meaning: in the manuals, and in the past jobs and kept replies that the person may see. The ten best pages, the ten best jobs and three replies are taken. If the question names a unit, only that unit is searched. All of this runs in the own database and on the own computer.
3. The model gets the question and these sources, nothing else. It has no tools. It returns sentences, and with each sentence the source and the exact words it rests on.
4. The program looks for these words in the stored source. Every number has to stand in them with the same unit, every name and part name in the source, and a sentence must not say the opposite. If one sentence fails, the whole answer is held back and the technician reads "I do not know" with the closest pages, and the question goes to the lead technician.

The check proves that the words are in the source. It cannot prove that they answer the question.

## Why a job of another branch cannot come out

The search for past jobs runs in the database with the rights of the person who asks. The row rule of the table lets a technician see the own branch only, so the program that builds the question for the model never holds a job of another branch. Neither the wording of a question nor the model can change that. `tests/attempts.py` makes 250 attempts, and the same attempts succeed when the rule is taken out.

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
.venv\Scripts\uvicorn assistant.web:app --port 8400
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
- no name, street or phone number of a customer is sent to the model, and nothing about the person who asks,
- the whole path works in a browser 360 pixels wide, by keyboard, without scripts, and passes the automatic check for WCAG 2.2 AA.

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

## Limits so far

- The free version of the model answers 500 questions a day (seen on 27 December 2026).
- A past job is missed when the technician and the note use entirely different words, such as "block of frost" and "iced up".
- The text of a warning is told apart from the next step by its place on the page. In a few flow charts a line too much is taken along, for example "Is there adequate fuel in tank?".
- Names of people who are not customers, such as a neighbor, are not recognized in a question or a note.
- Numbers inside drawings and wiring diagrams are only read in part. The text around them, tables and warnings are complete on the 30 pages that were compared by eye.
- The rules of the check were adjusted on the right answers and planted mistakes in `tests/`. How it does on answers it has not seen is measured with the 100 closed questions at the end.
- The name of the job's own customer is taken out of a note, with street, phone number and email address. Names of other people in a note are not recognized.

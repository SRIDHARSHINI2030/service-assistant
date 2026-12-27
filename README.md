# Service assistant

An assistant for the technicians of a heating and cooling company. A technician asks a question on the phone. The assistant looks it up in the equipment manuals and in past jobs of the own branch, and answers with the page it used. When the sources do not hold the answer, it says so and passes the question to a person.

Self-directed work to a simulated client brief. Tamberwick Heating and Cooling is a made-up company, and all jobs and people are generated. The manuals are real.

## State

Milestone 2 of 5 is built: a technician asks on the phone, the search finds the pages, the model proposes an answer, the program checks every sentence of it against the page, and one press opens the picture of that page with the passage marked. Past jobs in the answers, the lead technician's page and the owner's page come next.

## How an answer comes about

1. The question is looked up in the manuals in two ways, by words and by meaning. The ten best pages are taken. If the question names a unit, only its manual is searched. All of this runs in the own database and on the own computer.
2. The model gets the question and these ten pages, nothing else. It has no tools. It returns sentences, and with each sentence the page and the exact words it rests on.
3. The program looks for these words on the stored page. Every number has to stand in them with the same unit, every part name too, and a sentence must not say the opposite. If one sentence fails, the whole answer is held back and the technician reads "I do not know" with the closest pages.

The check proves that the words are on the page. It cannot prove that they answer the question.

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
```

Leave out `--jobs 5000` to get the full 250,000 jobs. The data script prints the accounts and their password.

The pictures of the pages are drawn from the original files, 22 MB in all. `.venv\Scripts\python -m manuals.fetch` downloads them one at a time and compares each with its checksum.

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
- a technician reaches no past job of another branch and no question of another person, and the test of the first rule fails without the rule,
- the model is sent the question and the pages, and nothing about the person,
- the whole path works in a browser 360 pixels wide, by keyboard, without scripts, and passes the automatic check for WCAG 2.2 AA.

Measurements:

```
.venv\Scripts\python -m questions.keywords          plain keyword search, the yardstick
.venv\Scripts\python -m questions.pages             the search of the assistant
.venv\Scripts\python -m tests.planted               every planted mistake and what the check says to it
.venv\Scripts\python -m questions.run open          asks the model the 50 open questions and marks the answers
```

## How it is laid out

- `manuals/`: which manuals, how they are read, the text of every page, and the numbers for the search by meaning
- `questions/`: the 150 questions, how they were made, and the measurements
- `jobs/`: units and notes for the past jobs, and 45 special jobs by which a leak between branches would show
- `fieldservice/`: database and data script of the field service platform, unchanged
- `db/`: what the assistant adds to that database
- `assistant/`: the service. `web.py` has the pages, `questions.py` the path of a question, `search.py` the search, `model.py` the model and `check.py` the check
- `tests/`: the tests, the right answers, the planted mistakes and the stand-in for the model

## Limits so far

- Numbers inside drawings and wiring diagrams are only read in part. The text around them, tables and warnings are complete on the 30 pages that were compared by eye.
- The rules of the check were adjusted on the right answers and planted mistakes in `tests/`. How it does on answers it has not seen is measured with the 100 closed questions at the end.
- The name of the job's own customer is taken out of a note, with street, phone number and email address. Names of other people in a note are not recognized.

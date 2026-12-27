# Service assistant

An assistant for the technicians of a heating and cooling company. A technician asks a question on the phone. The assistant looks it up in the equipment manuals and in past jobs of the own branch, and answers with the page it used. When the sources do not hold the answer, it says so and passes the question to a person.

Self-directed work to a simulated client brief. Tamberwick Heating and Cooling is a made-up company, and all jobs and people are generated. The manuals are real.

## State

Finished: the manuals and past jobs are in the database, 150 questions with their answers are written, and plain keyword search has been measured on the 50 open ones. The assistant itself is not built yet.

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

Put your passwords into `.env`, and fill the database:

```
.venv\Scripts\python -m assistant.migrate            the tables
.venv\Scripts\python -m manuals.load                 2,452 pages of eight manuals
.venv\Scripts\python fieldservice/generate.py --jobs 5000
.venv\Scripts\python -m jobs.fill                    units, notes and past jobs
```

Leave out `--jobs 5000` to get the full 250,000 jobs. The data script prints the accounts and their password.

## Tests

```
.venv\Scripts\pip install -r requirements-dev.txt
.venv\Scripts\pytest
```

The tests make a database of their own beside yours and delete it afterwards. They check that every answer to the 150 questions stands on the page it names, that a technician reaches no past job of another branch, that the test of this rule fails without the rule, that no customer is left in the notes, and that no warning in the manuals was lost when they were read.

`python -m questions.keywords` measures plain keyword search, the yardstick for the assistant.

## How it is laid out

- `manuals/`: which manuals, how they are read, and the text of every page
- `questions/`: the 150 questions, how they were made, and the keyword search
- `jobs/`: units and notes for the past jobs, and 45 special jobs by which a leak between branches would show
- `fieldservice/`: database and data script of the field service platform, unchanged
- `db/`: what the assistant adds to that database
- `assistant/`: the service

## Limits so far

- Numbers inside drawings and wiring diagrams are only read in part. The text around them, tables and warnings are complete on the 30 pages that were compared by eye.
- The name of the job's own customer is taken out of a note, with street, phone number and email address. Names of other people in a note are not recognized.

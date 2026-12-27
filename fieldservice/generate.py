"""Fills an empty database with made-up work for Tamberwick Heating and Cooling.

    python data/generate.py                  250,000 jobs, a little more than four years
    python data/generate.py --jobs 5000      a small set for trying things out

The same --jobs, --today, --time and --seed always give the same data. --time is the clock in Louisville
and decides which of today's jobs are done, running or still to come. Names are random combinations, phone
numbers use the 555-01 range that is kept for fiction, and email addresses use example.com.
"""

import argparse
import base64
import hashlib
import os
import pathlib
import random
import secrets
import sys
import time
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from zoneinfo import ZoneInfo

import psycopg

TECHNICIANS = {1: 16, 2: 15, 3: 12, 4: 9, 5: 8}
KNOWN = {1: ["Marcus Hale", "Dana Whitfield", "Luis Ortega", "Priya Nair", "Owen Baxter"], 2: ["Ravi Menon"]}
JOBS_PER_CUSTOMER = 6
HEAD_OFFICE = ZoneInfo("America/Kentucky/Louisville")
HISTORY_DAYS = 90
MESSAGE_DAYS = 7
STEP = 30

FIRST = ["Aaron", "Alice", "Amir", "Andre", "Anita", "Arjun", "Beth", "Brian", "Carla", "Carlos", "Chen", "Claire", "Dale", "Darius", "Denise", "Diego", "Donna", "Elena", "Emma", "Eric", "Esther", "Farah", "Felix", "Fiona", "Frank", "Gloria", "Grace", "Hannah", "Hector", "Helen", "Henry", "Hugo", "Ian", "Imani", "Irene", "Isaac", "Ivy", "Jack", "Jamal", "Jane", "Jorge", "Joyce", "Karen", "Karim", "Keith", "Kim", "Laura", "Leah", "Leo", "Linda", "Lucas", "Lucy", "Malik", "Maria", "Martin", "Maya", "Megan", "Miguel", "Mina", "Nadia", "Naomi", "Neil", "Nina", "Noah", "Nora", "Olga", "Omar", "Oscar", "Pablo", "Paula", "Peter", "Quinn", "Rachel", "Rahul", "Rosa", "Ruth", "Sam", "Sara", "Sean", "Sofia", "Stan", "Tara", "Theo", "Tina", "Tomas", "Uma", "Vera", "Victor", "Wade", "Wendy", "Yusuf", "Zoe"]
LAST = ["Abbott", "Adler", "Ahmed", "Alvarez", "Banks", "Barrett", "Bauer", "Bell", "Bishop", "Bose", "Brandt", "Briggs", "Burke", "Calder", "Castro", "Chan", "Cole", "Costa", "Cross", "Dalton", "Das", "Dean", "Diaz", "Doyle", "Drake", "Eaton", "Ellis", "Farrell", "Fischer", "Flores", "Ford", "Foster", "Garza", "Gibbs", "Grant", "Greene", "Gupta", "Hardy", "Hayes", "Holt", "Hughes", "Iqbal", "Jensen", "Joshi", "Kane", "Keller", "Khan", "Klein", "Lam", "Lane", "Larsen", "Lee", "Lopez", "Lowe", "Marsh", "Mason", "Mehta", "Mills", "Moreno", "Moss", "Nash", "Nguyen", "Nolan", "Ortiz", "Page", "Park", "Patel", "Perry", "Pierce", "Price", "Quinn", "Ramos", "Reed", "Reyes", "Rhodes", "Rossi", "Roy", "Sato", "Shah", "Shaw", "Silva", "Singh", "Stone", "Sutton", "Tran", "Vance", "Vega", "Wagner", "Walsh", "Ward", "Webb", "West", "Whitlow", "Wolfe", "Wright", "Yates", "Young", "Zhang"]
STREETS = ["Alder", "Ash", "Barley", "Birch", "Brook", "Canal", "Cedar", "Chapel", "Clover", "Creek", "Elm", "Fern", "Field", "Garden", "Grove", "Hazel", "Hickory", "Hill", "Juniper", "Lake", "Laurel", "Linden", "Maple", "Meadow", "Mill", "Oak", "Orchard", "Park", "Pine", "Poplar", "Quarry", "Ridge", "River", "Spring", "Stone", "Sycamore", "Valley", "Walnut", "Willow", "Wren"]
WAYS = ["Street", "Lane", "Court", "Avenue", "Road", "Drive"]

# kind: words of the customer, what the technician did, parts with their chance
WORK = {
    1: (["No heat since this morning", "The furnace clicks but does not start", "House is at 55 degrees", "Heat stops after a minute"],
        ["Cleaned the flame sensor, burner starts every time", "Replaced the igniter and tested three starts", "Gas valve was stuck, replaced it", "Reset the limit switch and changed the filter"],
        [(1, 0.35), (4, 0.3), (10, 0.08), (2, 0.3)]),
    2: (["AC runs but the air is warm", "Outside unit does not start", "Upstairs stays hot"],
        ["Replaced the run capacitor, outside unit starts", "Cleaned the coil, 18 degrees between intake and outlet", "Replaced the contactor"],
        [(3, 0.45), (8, 0.25), (2, 0.3)]),
    3: (["Water under the air handler", "Ceiling is wet below the unit"],
        ["Cleared the drain line and tested it with water", "Replaced the condensate pump"],
        [(9, 0.4)]),
    4: (["Loud rattle when it starts", "It whistles at night", "Banging in the ducts"],
        ["Tightened the panel and the blower mount", "Balanced the blower wheel", "Opened two closed dampers, pressure is normal"],
        [(2, 0.2)]),
    5: (["Yearly check", "Tune-up before the season"],
        ["Checked and cleaned the system, all values in range", "Yearly check done, filter changed"],
        [(2, 0.8), (3, 0.05)]),
    6: (["Thermostat screen is blank", "It does not follow the schedule"],
        ["Installed a new thermostat and set the schedule", "Replaced the batteries and set it up again"],
        [(6, 0.4), (7, 0.35)]),
    7: ([""], ["Changed the filter"], [(2, 1.0)]),
    8: (["Fan does not turn"], ["Replaced the blower motor and measured the current"], [(5, 1.0), (3, 0.5)]),
    9: (["New system, quote accepted"], ["Installed the new system, started it and showed the customer how to use it"], [(7, 0.6)]),
}
# What a new system costs without the work. These jobs, and most changes of a blower motor, start with a quote.
SYSTEMS = [("Gas furnace, 80,000 BTU", 389000), ("Heat pump, 3 ton", 645000), ("Air conditioner, 3 ton", 478000), ("Furnace and air conditioner, 3 ton", 792000)]
QUOTED = {8: 0.7, 9: 1.0}
WINTER = {1: 34, 2: 0, 3: 5, 4: 10, 5: 18, 6: 11, 7: 12, 8: 7, 9: 3}
SUMMER = {1: 0, 2: 34, 3: 12, 4: 9, 5: 16, 6: 10, 7: 11, 8: 5, 9: 3}
BETWEEN = {1: 6, 2: 6, 3: 6, 4: 11, 5: 38, 6: 11, 7: 14, 8: 4, 9: 4}


def season(day):
    """What kind of work comes in, and how many jobs fit into a technician's day."""
    if day.month in (12, 1, 2):
        return WINTER, (4, 5, 5)
    if day.month in (6, 7, 8):
        return SUMMER, (4, 5, 5)
    return BETWEEN, (3, 4, 4)


def money(amount):
    return f"${amount / 100:,.2f}"


def next_working_day(day):
    return day + timedelta(days={4: 3, 5: 2}.get(day.weekday(), 1))


def cents(value):
    return int(Decimal(value).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def hash_password(password):
    n, r, p, salt = 2**17, 8, 1, secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=256 * 1024 * 1024)
    return f"scrypt${n}${r}${p}${base64.b64encode(salt).decode()}${base64.b64encode(key).decode()}"


def admin_url():
    if "DATABASE_ADMIN_URL" in os.environ:
        return os.environ["DATABASE_ADMIN_URL"]
    settings = pathlib.Path(__file__).resolve().parent.parent / ".env"
    for line in settings.read_text(encoding="utf-8").splitlines() if settings.exists() else []:
        name, _, value = line.partition("=")
        if name.strip() == "DATABASE_ADMIN_URL":
            return value.strip()
    sys.exit("DATABASE_ADMIN_URL is not set. Copy .env.example to .env first.")


class Company:
    def __init__(self, db, rng, today, time_of_day):
        self.rng, self.today = rng, today
        self.now = datetime.combine(today, time_of_day, HEAD_OFFICE)
        self.branches = {row[0]: row for row in db.execute(
            "select id, name, time_zone, opens_at, closes_at, travel_minutes, labor_cents_per_hour, tax_rate, payment_days from branch")}
        self.kinds = {row[0]: row for row in db.execute("select id, planned_minutes, urgent from job_kind")}
        self.parts = {row[0]: row for row in db.execute("select id, name, price_cents from part")}
        self.rows = {name: [] for name in COLUMNS}
        self.ids = dict.fromkeys(COLUMNS, 0)
        self.zones, self.staff, self.lent, self.names = {}, {}, {}, {}

    def add(self, table, *values):
        self.ids[table] += 1
        self.rows[table].append((self.ids[table], *values))
        return self.ids[table]

    def name(self):
        return f"{self.rng.choice(FIRST)} {self.rng.choice(LAST)}"

    def at(self, branch, day, minutes):
        """Local clock time of the branch, as a moment with its offset."""
        zone = self.zones.setdefault(branch, ZoneInfo(self.branches[branch][2]))
        return datetime(day.year, day.month, day.day, tzinfo=zone) + timedelta(minutes=minutes)

    def add_people(self, password_hash, customers_per_branch):
        self.add("app_user", None, "owner", "Judith Tamber", "owner@example.com", password_hash)
        for branch, (_, city, *_rest) in self.branches.items():
            at = f"{city.lower().replace(' ', '')}@example.com"
            dispatchers = [["Dora Whitlow", self.name()], [self.name(), self.name()]][branch != 1]
            for i, person in enumerate(dispatchers, 1):
                self.add("app_user", branch, "dispatcher", person, f"dispatcher{i}.{at}", password_hash)
            technicians = []
            for i in range(TECHNICIANS[branch]):
                person = KNOWN.get(branch, [])[i] if i < len(KNOWN.get(branch, [])) else self.name()
                user = self.add("app_user", branch, "technician", person, f"technician{i + 1}.{at}", password_hash)
                technicians.append((self.add("technician", branch, user, person), person))
            customers = []
            for i in range(customers_per_branch[branch]):
                person = self.name()
                # Two customers in each branch can sign in. The others would get their account by mail.
                user = self.add("app_user", branch, "customer", person, f"customer{i + 1}.{at}", password_hash) if i < 2 else None
                street = f"{self.rng.randint(1, 1999)} {self.rng.choice(STREETS)} {self.rng.choice(WAYS)}"
                customers.append(self.add("customer", branch, user, person, f"502 555 01{self.rng.randint(0, 99):02}", street, city))
                self.names[customers[-1]] = person
            self.staff[branch] = (dispatchers, technicians, customers)

    def add_loans(self):
        """Ravi Menon helps out in Louisville for three days, and someone from Evansville goes next week."""
        for home, to, first in ((2, 1, 0), (4, 5, 7)):
            technician = self.staff[home][1][0][0]
            days = (self.today + timedelta(days=first), self.today + timedelta(days=first + 2))
            self.add("loan", technician, home, to, *days)
            self.lent[technician] = days

    def is_lent(self, technician, day):
        first, last = self.lent.get(technician, (day, day - timedelta(days=1)))
        return first <= day <= last

    def plan_day(self, day, share=1.0):
        """Gives (branch, technician, start, kind) for one working day of the whole company."""
        weights, per_day = season(day)
        kinds, chances = list(weights), list(weights.values())
        for branch, (_, _, _, opens, closes, travel, *_rest) in self.branches.items():
            begin, end = opens.hour * 60, closes.hour * 60
            for technician in self.staff[branch][1]:
                clock = begin
                for _ in range(self.rng.choice(per_day)):
                    kind = self.rng.choices(kinds, chances)[0]
                    minutes = self.kinds[kind][1]
                    if clock + minutes > end:
                        break
                    if self.rng.random() < share:
                        yield branch, technician, clock, kind
                    clock += minutes + travel + self.rng.choice((0, 0, STEP))
                    clock += -clock % STEP

    def add_job(self, day, branch, technician, clock, kind):
        rng = self.rng
        dispatchers, _, customers = self.staff[branch]
        minutes, urgent = self.kinds[kind][1:]
        says, notes, part_chances = WORK[kind]
        customer = rng.choice(customers)
        starts = self.at(branch, day, clock)
        # Nobody asks after today, whatever day the visit is on.
        asked_on = min(day - timedelta(days=0 if urgent and clock > 600 else rng.randint(1, 5)), self.today - timedelta(days=1))
        asked = self.at(branch, asked_on, rng.randint(420, 480))
        ends = starts + timedelta(minutes=minutes)
        worked = done = note = None
        # One in twenty of today's jobs has not been started although its time has come.
        started = starts < self.now and not (day == self.today and rng.random() < 0.05)
        finished = False
        if started:
            worked = max(10, round(minutes * rng.uniform(0.6, 1.3)))
            done = starts + timedelta(minutes=worked)
            finished = done < self.now
            note = rng.choice(notes)
        if not finished:
            worked = done = note = None
        status = "finished" if finished else "started" if started else "booked"
        job = self.add("job", branch, customer, kind, status, urgent, rng.choice(says), day, "morning" if clock < 720 else "afternoon",
                       minutes, asked, starts if started else None, done, worked, note)
        self.add("booking", branch, job, technician[0], "active", starts, ends, ends + timedelta(minutes=self.branches[branch][5]))
        self.note(branch, job, asked, "Customer", "requested")
        self.note(branch, job, asked + timedelta(minutes=rng.randint(2, 60)), rng.choice(dispatchers), "booked")
        agreed = self.add_quote(branch, job, customer, kind, minutes, asked, started) if rng.random() < QUOTED.get(kind, 0) else None
        if started:
            self.note(branch, job, starts, technician[1], "started")
        if finished:
            self.note(branch, job, done, technician[1], "finished")
            self.add_invoice(day, branch, job, customer, worked, done, part_chances, agreed)

    def note(self, branch, job, at, who, what, words=""):
        """The history of a job. It is only kept for the last months."""
        if (self.today - at.date()).days <= HISTORY_DAYS:
            self.add("job_event", branch, job, at, who, what, words)

    def tell(self, branch, job, at, to, subject, body):
        if 0 <= (self.today - at.date()).days <= MESSAGE_DAYS:
            self.add("message", branch, job, at, to, subject, body)

    def add_up(self, lines, tax_rate):
        """Lines are (kind, part, what, units, price). Gives them with their amounts, and subtotal, tax and total."""
        full = [(*line, cents(Decimal(line[3]) * line[4] / 60) if line[0] == "labor" else line[3] * line[4]) for line in lines]
        subtotal = sum(line[5] for line in full)
        tax = cents(subtotal * tax_rate)
        return full, subtotal, tax, subtotal + tax

    def add_quote(self, branch, job, customer, kind, minutes, asked, started):
        """The customer accepts one version. Every sixth time the first one was corrected before."""
        rng, (rate, tax_rate) = self.rng, self.branches[branch][6:8]
        if kind == 9:
            what, price = rng.choice(SYSTEMS)
            lines = [("other", None, what, 1, price), ("labor", None, "Labor", minutes, rate), ("part", 7, self.parts[7][1], 1, self.parts[7][2])]
        else:
            lines = [("part", 5, self.parts[5][1], 1, self.parts[5][2]), ("labor", None, "Labor", minutes, rate), ("part", 3, self.parts[3][1], 1, self.parts[3][2])]
        dispatcher, name = rng.choice(self.staff[branch][0]), self.names[customer]
        at, versions = asked + timedelta(minutes=rng.randint(30, 90)), [lines]
        if rng.random() < 1 / 6:
            versions.insert(0, lines[:-1])
        for version, items in enumerate(versions, 1):
            full, *sums = self.add_up(items, tax_rate)
            last = version == len(versions)
            answered = at + timedelta(minutes=rng.randint(20, 300)) if last and (started or kind == 9) else None
            status = "accepted" if answered else "sent" if last else "replaced"
            quote = self.add("quote", branch, job, version, status, at, at, at + timedelta(minutes=rng.randint(3, 19)) if last else None, answered, tax_rate, *sums)
            for position, line in enumerate(full, 1):
                self.add("quote_line", branch, quote, position, *line)
            self.note(branch, job, at, dispatcher, "quote sent", f"Quote {version}, {money(sums[2])}")
            self.tell(branch, job, at, name, f"Quote {version}", f"The quote comes to {money(sums[2])} with tax. Please sign in to accept or decline it.")
            if answered:
                self.note(branch, job, answered, name, "quote accepted", f"Quote {version}, {money(sums[2])}")
                self.tell(branch, job, answered, f"Office, {self.branches[branch][1]}", f"Quote {version} accepted", f"{name} has accepted quote {version}, {money(sums[2])}.")
            at += timedelta(minutes=rng.randint(60, 150))
        return (quote, lines) if status == "accepted" else None

    def add_invoice(self, day, branch, job, customer, worked, done, part_chances, agreed):
        rng, (rate, tax_rate) = self.rng, self.branches[branch][6:8]
        lines = [("labor", None, "Labor", worked, rate)]
        for part, chance in part_chances:
            if rng.random() < chance:
                _, name, price = self.parts[part]
                quantity = rng.choice((1, 1, 1, 2)) if part == 2 else 1
                self.add("job_part", branch, job, part, name, quantity, price)
                lines.append(("part", part, name, quantity, price))
        quote, lines = agreed or (None, lines)
        full, *sums = self.add_up(lines, tax_rate)

        sending = next_working_day(day)
        sent = self.at(branch, sending, rng.randint(480, 600)) if sending < self.today else None
        paid = None
        # Most customers pay within the month. After four months nothing is open any more.
        age = (self.today - day).days
        if sent and (age > 120 or rng.random() < min(0.985, age / 45)):
            paid = self.at(branch, sending + timedelta(days=rng.randint(0, min(25, (self.today - sending).days - 1))), rng.randint(605, 1200))
        status = "paid" if paid else "sent" if sent else "draft"
        invoice = self.add("invoice", branch, job, customer, status, done, tax_rate, *sums, quote, sent, sending + timedelta(days=self.branches[branch][8]) if sent else None, paid)
        for position, line in enumerate(full, 1):
            self.add("invoice_line", branch, invoice, position, *line)
        if sent:
            self.note(branch, job, sent, rng.choice(self.staff[branch][0]), "invoice sent", money(sums[2]))
            self.tell(branch, job, sent, self.names[customer], "Your invoice", f"{money(sums[2])} to pay. Please sign in to pay by card.")
        if paid and (self.today - paid.date()).days <= HISTORY_DAYS:
            checkout = f"cs_test_made_up_{invoice}"
            self.rows["checkout"].append((checkout, branch, invoice, 1, sums[2], "paid", paid))
            self.add("payment", branch, invoice, checkout, f"pi_made_up_{invoice}", sums[2], paid)
            self.note(branch, job, paid, "System", "invoice paid", f"{money(sums[2])} by card")
            self.tell(branch, job, paid, self.names[customer], "Thank you for your payment", f"We received {money(sums[2])}.")

    def add_waiting(self):
        weights, _ = season(self.today)
        kinds = [kind for kind in weights if kind <= 6]
        for branch, (_, _, customers) in self.staff.items():
            for _ in range(self.rng.randint(4, 9)):
                kind = self.rng.choices(kinds, [weights[kind] for kind in kinds])[0]
                minutes, urgent = self.kinds[kind][1:]
                asked = self.at(branch, self.today - timedelta(days=self.rng.randint(1, 2)), self.rng.randint(480, 1000))
                job = self.add("job", branch, self.rng.choice(customers), kind, "requested", urgent, self.rng.choice(WORK[kind][0]),
                               self.today + timedelta(days=self.rng.randint(0, 4)), self.rng.choice(("morning", "afternoon", "any")),
                               minutes, asked, None, None, None, None)
                self.note(branch, job, asked, "Customer", "requested")


COLUMNS = {
    "app_user": "branch_id, role, name, email, password_hash",
    "technician": "branch_id, user_id, name",
    "customer": "branch_id, user_id, name, phone, street, city",
    "loan": "technician_id, home_branch_id, to_branch_id, first_day, last_day",
    "job": "branch_id, customer_id, kind_id, status, urgent, details, wanted_on, wanted_part, planned_minutes, requested_at, started_at, finished_at, worked_minutes, work_notes",
    "booking": "branch_id, job_id, technician_id, state, starts_at, ends_at, free_at",
    "job_part": "branch_id, job_id, part_id, name, quantity, price_cents",
    "job_event": "branch_id, job_id, at, who, what, note",
    "quote": "branch_id, job_id, version, status, created_at, sent_at, opened_at, answered_at, tax_rate, subtotal_cents, tax_cents, total_cents",
    "quote_line": "branch_id, quote_id, position, kind, part_id, what, units, price_cents, amount_cents",
    "invoice": "branch_id, job_id, customer_id, status, created_at, tax_rate, subtotal_cents, tax_cents, total_cents, quote_id, sent_at, due_on, paid_at",
    "invoice_line": "branch_id, invoice_id, position, kind, part_id, what, units, price_cents, amount_cents",
    "checkout": "branch_id, invoice_id, attempt, amount_cents, state, created_at",
    "payment": "branch_id, invoice_id, checkout_id, reference, amount_cents, received_at",
    "message": "branch_id, job_id, at, recipient, subject, body",
}
NUMBERED = {"job": 9, "invoice": 4}  # place of the date by which the numbers of a branch run


def give_numbers(company, table):
    """Job and invoice numbers run per branch in the order of time."""
    last, place = {}, NUMBERED[table] + 1
    numbered = {}
    for row in sorted(company.rows[table], key=lambda row: (row[place], row[0])):
        last[row[1]] = last.get(row[1], 10000) + 1
        numbered[row[0]] = last[row[1]]
    company.rows[table] = [(*row, numbered[row[0]]) for row in company.rows[table]]
    return last


def load(db, company):
    for table, columns in COLUMNS.items():
        columns += ", number" if table in NUMBERED else ""
        # The triggers would write numbers, history and invoices a second time. The booking rule is
        # not a trigger and stays on, so data with an overlap cannot be loaded.
        db.execute(f"alter table {table} disable trigger user")
        with db.cursor().copy(f"copy {table} (id, {columns}) from stdin") as copy:
            # The history and the messages are numbered in the order of time, like in real life.
            rows = company.rows[table]
            for row in ((n, *row[1:]) for n, row in enumerate(sorted(rows, key=lambda row: row[3]), 1)) if table in ("job_event", "message") else rows:
                copy.write_row(row)
        db.execute(f"alter table {table} enable trigger user")
        if company.ids[table]:
            db.execute(f"select setval(pg_get_serial_sequence('{table}', 'id'), {company.ids[table]})")


def main():
    options = argparse.ArgumentParser(description="Fills an empty database with made-up work.")
    options.add_argument("--jobs", type=int, default=250_000)
    options.add_argument("--today", type=date.fromisoformat, default=datetime.now(HEAD_OFFICE).date(), help="day in Louisville, for example 2026-12-28")
    options.add_argument("--time", type=lambda text: datetime.strptime(text, "%H:%M").time(), default=datetime.now(HEAD_OFFICE).time(), help="clock in Louisville, for example 13:10")
    options.add_argument("--seed", type=int, default=2026)
    given = options.parse_args()
    started = time.perf_counter()

    with psycopg.connect(admin_url()) as db:
        if db.execute("select exists (select from app_user)").fetchone()[0]:
            sys.exit("This database already has data in it. Nothing was changed.")
        password = os.environ.get("DEMO_PASSWORD") or secrets.token_urlsafe(9)
        company = Company(db, random.Random(given.seed), given.today, given.time)
        whole = sum(TECHNICIANS.values())
        company.add_people(hash_password(password), {b: max(20, given.jobs // JOBS_PER_CUSTOMER * n // whole) for b, n in TECHNICIANS.items()})

        day = given.today - timedelta(days=1)
        while company.ids["job"] < given.jobs:
            if day.weekday() < 5:
                for job in list(company.plan_day(day)):
                    if company.ids["job"] < given.jobs:
                        company.add_job(day, *job)
            day -= timedelta(days=1)
        company.add_loans()
        for ahead, share in enumerate((0.8, 0.6, 0.45, 0.3, 0.2, 0.1, 0.1)):
            day = given.today + timedelta(days=ahead)
            if day.weekday() < 5:
                for branch, technician, clock, kind in list(company.plan_day(day, share)):
                    # The home branch keeps only the first hours of a technician it has lent.
                    if clock < 600 or not company.is_lent(technician[0], day):
                        company.add_job(day, branch, technician, clock, kind)
        company.add_waiting()

        for table, what in (("job", "job"), ("invoice", "invoice")):
            for branch, last in give_numbers(company, table).items():
                db.execute("insert into branch_counter values (%s, %s, %s)", (branch, what, last))
        load(db, company)

    with psycopg.connect(admin_url(), autocommit=True) as db:
        db.execute("vacuum analyze")
        size = db.execute("select pg_size_pretty(pg_database_size(current_database()))").fetchone()[0]
    print(f"{company.ids['job']:,} jobs, {company.ids['invoice']:,} invoices, {company.ids['customer']:,} customers. Database {size}, {time.perf_counter() - started:.0f} s.")
    print("Accounts: owner@example.com, dispatcher1.louisville@example.com, technician1.louisville@example.com,")
    print("customer1.louisville@example.com, and the same for nashville, lexington, evansville and bowlinggreen.")
    print(f"Password for all of them: {password}")


if __name__ == "__main__":
    main()

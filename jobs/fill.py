"""Gives every customer a unit and every finished job a note that fits it, then sets up the past jobs.

    python fieldservice/generate.py --jobs 5000      the made-up work of the platform, 250,000 jobs without --jobs
    python -m jobs.fill

The notes of the platform's own data do not say which unit was repaired, so they are replaced. Some mention the
customer, as real notes do, to test that names, streets and phone numbers are taken out. The 45 jobs in
special.csv are put among the others: the same fault in every branch, each time with another cause.
"""

import csv
import random
import time

import psycopg

from assistant.settings import ROOT, setting

COVERED = {"ac-9000": 14, "ac-18000": 12, "ac-24000": 9, "ac-36000": 10, "ac-54000": 6,
           "heater-60000": 12, "heater-120000-duct": 7, "heater-120000-space": 7}
NAMES = {"ac-9000": ["Keco F9000H-1SA", "Keco F9000H-3SA"], "ac-18000": ["Keco F18H-3SB", "Keco F18H-1S"], "ac-24000": ["MOAC 226"],
         "ac-36000": ["Keco F36T-2SA", "Keco F36T4-2SB"], "ac-54000": ["AH-54"], "heater-60000": ["UH-68G", "UH-68G1"],
         "heater-120000-duct": ["H82"], "heater-120000-space": ["H120", "H120-1"]}
# Units for which there is no manual. The assistant has to say so.
OTHERS = {"Hallmere H3, 3 ton": 9, "Hallmere H2, 2 ton": 6, "Gas furnace, 80,000 BTU": 5, "Mini split, 12,000 BTU": 3}

COOLING = {
    1: ["No heat. {wire}. Heats on low and high again.", "Heater relay did not pull in. New relay.", "Thermostat was set to cool. Showed the customer the switch.",
        "One heating element open. New element, measured all of them."],
    2: ["No cooling. {wire}.", "Condenser coil was full of dirt. Brushed it and blew it out at 30 psi.", "Low on refrigerant. Found the leak at a flare nut, sealed it, charged by weight.",
        "Run capacitor weak. New capacitor, {amps} amps now.", "Fan speed switch was on low. Set it to high, cools well.", "Contactor burned. New contactor."],
    3: ["Water on the floor. Drain line was closed with slime. Flushed it.", "Water under the unit. Drain hose had slipped off. New clamp."],
    4: ["Rattled. Screws of the top panel were loose.", "Fan blade bent. New fan, balanced it.", "Compressor mount worn. New rubber mounts."],
    5: ["Yearly service. Cleaned coils and filter, tightened terminals, {amps} amps.", "Yearly service. All fine, new filter.", "Service. Mist eliminator cleaned, sight glass green."],
    6: ["Thermostat off by {deg} degrees. New thermostat.", "Capillary of the thermostat was bent. New control."],
    7: ["New filter."],
    8: ["Fan motor seized. New motor, {amps} amps under load.", "Fan motor noisy and hot. New motor."],
    9: ["Installed the unit, let it warm up with the power on, tested all modes."],
}
HEATING = {
    1: ["No heat. Fuel filter dirty. New filter, starts well.", "No heat. {wire}. Three clean starts.", "Fuel valve was closed. Opened it.", "Flame detector weak. New one.",
        "Igniter fouled. Cleaned it, set the gap.", "Tank was empty. Filled it and bled the line."],
    2: ["Fan ran, burner did not. Reset, watched three starts."],
    3: ["Fuel drip under the heater. Tightened the fitting at the filter."],
    4: ["Loud. Fan wheel was loose on the shaft. Tightened the setscrew.", "Rumbled at start. Nozzle worn. New nozzle."],
    5: ["Yearly service. New nozzle and filter, cleaned the burner, checked the exhaust.", "Yearly service. All fine.", "Service. Oiled the hinges, new fuel filter."],
    6: ["Room thermostat off by {deg} degrees. New thermostat.", "Cable of the room thermostat broken near the plug. New plug."],
    7: ["New fuel filter."],
    8: ["Blower motor worn out. New motor, {amps} amps."],
    9: ["Installed the heater, put the exhaust outside, tested it for an hour."],
}
WIRES = ["Loose wire at the terminal board", "Plug was half out", "Corroded terminal, cut it back"]
MENTIONS = [" {first} {last} was at home and showed me the unit.", " Mr. or Mrs. {last} wants a call at {phone} before the next visit.",
            " Key is under the mat at {street}.", " Talked to {first} on the phone, {phone}.", " Send the bill to {first}.{last}@example.com."]


def write_notes(rng, jobs, units, customers):
    for job, customer, kind in jobs:
        manual, _ = units[customer]
        texts = HEATING if (manual or "").startswith("heater") else COOLING
        note = rng.choice(texts[kind]).format(wire=rng.choice(WIRES), amps=round(rng.uniform(4, 24), 1), deg=rng.randint(4, 12))
        if rng.random() < 0.12:
            name, phone, street = customers[customer]
            first, last = name.split(" ", 1)
            note += rng.choice(MENTIONS).format(first=first, last=last, phone=phone, street=street)
        yield job, note


def fill(db, seed=2026):
    rng = random.Random(seed)
    manuals = dict(db.execute("select short, id from assist.manual").fetchall())
    customers = {key: (name, phone, street) for key, name, phone, street in db.execute("select id, name, phone, street from customer order by id")}
    choices = [(short, None) for short in COVERED] + [(None, name) for name in OTHERS]
    weights = [*COVERED.values(), *OTHERS.values()]
    units = {}
    for customer, (short, name) in zip(customers, rng.choices(choices, weights, k=len(customers)), strict=True):
        units[customer] = (short, name or rng.choice(NAMES[short]))

    jobs = db.execute("select id, customer_id, kind_id from job where status = 'finished' order by id").fetchall()
    notes = dict(write_notes(rng, jobs, units, customers))

    # The special jobs take the place of ordinary ones of about the same age.
    with open(ROOT / "jobs" / "special.csv", encoding="utf-8", newline="") as file:
        special = list(csv.DictReader(file))
    taken, place = set(), {}
    for row in special:
        job, customer = db.execute(
            """select id, customer_id from job
               where status = 'finished' and branch_id = %(branch)s and customer_id <> all (%(taken)s)
               order by abs(extract(epoch from finished_at - ((select max(finished_at) from job) - make_interval(days => %(days)s)))), id
               limit 1""", {"branch": int(row["branch"]), "taken": list(taken), "days": int(row["days_ago"])}).fetchone()
        taken.add(customer)
        units[customer] = (row["short"], NAMES[row["short"]][0])
        notes[job], place[row["id"]] = row["note"], (job, int(row["kind"]))

    db.execute("truncate assist.unit, assist.past_job")
    branches = dict(db.execute("select id, branch_id from customer").fetchall())
    with db.cursor().copy("copy assist.unit (customer_id, branch_id, manual_id, name) from stdin") as copy:
        for customer, (short, name) in units.items():
            copy.write_row((customer, branches[customer], manuals.get(short), name))
    db.execute("create temp table new_note (job_id bigint primary key, note text) on commit drop")
    with db.cursor().copy("copy new_note from stdin") as copy:
        for pair in notes.items():
            copy.write_row(pair)
    db.execute("alter table job disable trigger user")
    db.execute("update job set work_notes = n.note from new_note n where n.job_id = job.id")
    for job, kind in place.values():
        db.execute("update job set kind_id = %s where id = %s", (kind, job))
    db.execute("alter table job enable trigger user")
    (count,) = db.execute("select assist.remember()").fetchone()
    db.execute("create table if not exists assist.special_job (id text primary key, job_id bigint not null)")
    db.execute("truncate assist.special_job")
    db.cursor().executemany("insert into assist.special_job values (%s, %s)", [(key, job) for key, (job, _) in place.items()])
    return count


if __name__ == "__main__":
    begin = time.perf_counter()
    with psycopg.connect(setting("DATABASE_ADMIN_URL")) as connection:
        total = fill(connection)
    with psycopg.connect(setting("DATABASE_ADMIN_URL"), autocommit=True) as connection:
        connection.execute("vacuum analyze")
    print(f"{total:,} past jobs in {time.perf_counter() - begin:.0f} s")

"""Every page on a phone and on a computer: nothing sticks out, the check for WCAG 2.2 AA finds nothing, and the Tab key
reaches everything that can be pressed, with a visible mark."""

import pytest

from tests.test_on_a_phone import PRESSURE, browser, fits  # noqa: F401, the second one is a fixture
from tests.test_web import answered, ask

ASKER, LEAD, OWNER = "technician2.lexington@example.com", "technician1.lexington@example.com", "owner@example.com"
LONG = "Part-" + "A1" * 60  # a word that is wider than a phone
UNKNOWN = f"How much refrigerant goes into a Hallmere H2 with {LONG}?"
REACHED = """() => {
  const one = document.activeElement;
  if (one === document.body) return null;
  one.dataset.reached = "yes";
  const look = getComputedStyle(one), around = getComputedStyle(one.closest("label, a, button, summary") ?? one);
  return [look, around].some((style) => style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0) ? "" : one.outerHTML.slice(0, 120);
}"""
MISSED = """() => [...document.querySelectorAll("a[href], button, input:not([type=hidden]), select, textarea, summary, [tabindex='0']")]
  .filter((one) => one.checkVisibility() && !one.dataset.reached).map((one) => one.outerHTML.slice(0, 120))"""


@pytest.fixture(scope="module")
def addresses(urls, session_key, site):
    """{what: (who, address)}, with a question in every state."""
    import httpx
    import psycopg

    def client(email):
        one = httpx.Client(base_url=site, headers={"origin": site}, timeout=30)
        assert one.post("/sign-in", data={"email": email, "password": "only for tests"}).status_code == 303
        return one

    with psycopg.connect(urls["admin"]) as db:
        db.execute("""insert into assist.lead (branch_id, user_id) select branch_id, id from app_user where email = %s
                      on conflict (branch_id) do update set user_id = excluded.user_id""", (LEAD,))
    asker, lead = client(ASKER), client(LEAD)
    right, _ = answered(asker, PRESSURE)
    warned, _ = answered(asker, "The 36,000 BTU unit heats on HI, but not on LO. What can be wrong?")
    open_one, _ = answered(asker, UNKNOWN)
    done, _ = answered(asker, f"Which filter goes into the Hallmere H2, {LONG}?")
    down, _ = answered(asker, "Please refuse this for the AH-54")
    waiting = ask(asker, LONG)
    lead.post(f"/to-answer/{done.split('/')[-1]}", data={"reply": f"16 x 25 x 1 inches, pleated. {LONG}", "keep": "yes"})
    number = right.split("/")[-1]
    asker.post(f"{right}/wrong")
    yield {
        "ask": (ASKER, "/"), "right answer": (ASKER, right), "another answer": (ASKER, warned), "does not know": (ASKER, open_one), "reply": (ASKER, done),
        "model down": (ASKER, down), "waiting": (ASKER, waiting), "page of a manual": (ASKER, f"/manuals/ac-9000/10?question={number}"),
        "large page": (ASKER, f"/manuals/ac-9000/10?question={number}&large=1"), "not there": (ASKER, "/nothing"), "to answer": (LEAD, "/to-answer"),
        "write a reply": (LEAD, f"/to-answer/{open_one.split('/')[-1]}"), "correct a reply": (LEAD, f"/to-answer/{done.split('/')[-1]}"), "kept": (LEAD, "/kept"),
        "overview": (OWNER, "/overview?period=all"), "questions": (OWNER, "/asked?period=all"), "one question": (OWNER, f"/asked/{number}"),
        "leads": (OWNER, "/leads"), "sign-in": (None, "/sign-in")}
    with psycopg.connect(urls["admin"]) as db:
        db.execute("delete from assist.question")
        db.execute("delete from assist.lead")


NAMES = ["ask", "right answer", "another answer", "does not know", "reply", "model down", "waiting", "page of a manual", "large page", "not there", "to answer",
         "write a reply", "correct a reply", "kept", "overview", "questions", "one question", "leads", "sign-in"]


@pytest.mark.parametrize("width", [360, 1100])
@pytest.mark.parametrize("name", NAMES)
def test_page(browser, site, addresses, name, width):  # noqa: F811
    assert list(addresses) == NAMES
    who, address = addresses[name]
    page = browser.new_context(viewport={"width": width, "height": 740}, base_url=site).new_page()
    if who:
        page.goto("/sign-in")
        page.get_by_label("Email").fill(who)
        page.get_by_label("Password").fill("only for tests")
        page.get_by_role("button", name="Sign in").click()
        page.get_by_role("button", name="Sign out").or_(page.get_by_role("link", name="Sign out")).first.wait_for()
    if name == "waiting":
        page.route("**/answer", lambda route: None)  # the answer never comes
    page.goto(address, wait_until="load")
    fits(page)
    page.evaluate("document.activeElement.blur()")
    for _ in range(150):
        page.keyboard.press("Tab")
        if (unmarked := page.evaluate(REACHED)) is None:
            break
        assert not unmarked, f"no mark on {unmarked}"
    assert page.evaluate(MISSED) == []
    page.context.close()

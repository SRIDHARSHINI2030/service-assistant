"""The whole path in a real browser, 360 pixels wide."""

import os

import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import expect, sync_playwright

from tests.planted import questions

PRESSURE = questions()["O008"]["question"]


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        yield playwright.chromium.launch(executable_path=os.environ.get("CHROME_PATH"))


@pytest.fixture
def phone(browser, site):
    """Opens a page as the technician of Lexington, 360 pixels wide, and watches for errors."""
    contexts, faults = [], []

    def open_page(**more):
        context = browser.new_context(viewport={"width": 360, "height": 740}, base_url=site, **more)
        contexts.append(context)
        page = context.new_page()
        page.on("console", lambda message: faults.append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda fault: faults.append(str(fault)))
        page.goto("/")
        page.get_by_label("Email").fill("technician1.lexington@example.com")
        page.get_by_label("Password").fill("only for tests")
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name="What do you need to know?")).to_be_visible()
        return page

    yield open_page
    for context in contexts:
        context.close()
    assert not faults


def fits(page):
    """Nothing sticks out to the side, and the automatic check for WCAG 2.2 AA finds nothing."""
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    found = Axe().run(page, options={"runOnly": ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]})
    assert found.violations_count == 0, found.generate_report()


def test_from_the_question_to_the_marked_page(phone):
    page = phone()
    fits(page)
    page.get_by_label("Your question").fill(PRESSURE)
    page.get_by_role("button", name="Ask").click()
    expect(page.locator(".said")).to_contain_text("470 to 490 psig")
    fits(page)
    page.get_by_role("link", name="Show the page").first.click()
    expect(page.get_by_role("heading", level=1)).to_have_text("TM 9-4120-400-14, page 1-5")
    assert page.get_by_role("img").evaluate("async (image) => { await image.decode(); return image.naturalWidth }") == 1200
    marks = [mark.bounding_box() for mark in page.locator("rect").all()]
    picture = page.get_by_role("img").bounding_box()
    assert len(marks) == 3
    for mark in marks:
        assert picture["y"] < mark["y"] < picture["y"] + picture["height"] * 0.6
        assert mark["width"] > 100
    fits(page)
    page.get_by_role("link", name="Larger").click()
    expect(page.locator("#mark")).to_be_in_viewport()
    fits(page)
    page.get_by_role("link", name="Back to the answer").click()
    expect(page.locator(".said")).to_be_visible()


def test_no_answer(phone):
    page = phone()
    page.get_by_label("Your question").fill("How much refrigerant goes into a Hallmere H3?")
    page.get_by_role("button", name="Ask").click()
    expect(page.get_by_role("heading", name="I do not know")).to_be_visible()
    fits(page)


def test_without_scripts(phone):
    page = phone(java_script_enabled=False)
    page.get_by_label("Your question").fill(PRESSURE)
    page.get_by_role("button", name="Ask").click()
    page.get_by_role("button", name="Get the answer").click()
    expect(page.locator(".said")).to_contain_text("470 to 490 psig")


def test_by_keyboard_alone(phone):
    page = phone()
    page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="Skip to the page")).to_be_focused()
    for _ in range(3):
        page.keyboard.press("Tab")
    expect(page.get_by_label("Your question")).to_be_focused()
    page.keyboard.type(PRESSURE)
    for _ in range(2):
        page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(page.locator(".result")).to_be_focused()
    for _ in range(3):  # two references, then the page
        page.keyboard.press("Tab")
    expect(page.get_by_role("link", name="Show the page").first).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.get_by_role("heading", level=1)).to_have_text("TM 9-4120-400-14, page 1-5")


def test_two_windows_question_and_reply(browser, site, admin):
    """The technician asks on the phone, the lead technician replies on a computer, and the reply appears by itself."""
    admin.execute("""insert into assist.lead (branch_id, user_id) select branch_id, id from app_user where email = 'technician1.evansville@example.com'
                     on conflict (branch_id) do update set user_id = excluded.user_id""")
    admin.commit()

    def window(number, width):
        page = browser.new_context(viewport={"width": width, "height": 800}, base_url=site).new_page()
        page.goto("/")
        page.get_by_label("Email").fill(f"technician{number}.evansville@example.com")
        page.get_by_label("Password").fill("only for tests")
        page.get_by_role("button", name="Sign in").click()
        expect(page.get_by_role("heading", name="What do you need to know?")).to_be_visible()
        return page

    asker, lead = window(2, 360), window(1, 1100)
    lead.get_by_role("link", name="To answer").click()
    expect(lead.get_by_role("heading", name="No question is waiting")).to_be_visible()
    fits(lead)
    question = "Which filter goes into the Hallmere H2?"
    asker.get_by_label("Your question").fill(question)
    asker.get_by_role("button", name="Ask").click()
    expect(asker.get_by_role("heading", name="Your question is with")).to_be_visible()
    fits(asker)
    lead.get_by_role("link", name="New questions have come in").click(timeout=12_000)  # it came by itself
    lead.get_by_role("link", name=question).click()
    fits(lead)
    lead.get_by_label("Your reply").fill("16 x 25 x 1 inches, pleated. There is a box of them in the van.")
    expect(lead.get_by_label("Keep it for my branch")).to_be_checked()
    lead.get_by_role("button", name="Send the reply").click()
    expect(asker.get_by_text("16 x 25 x 1 inches, pleated.")).to_be_visible(timeout=12_000)  # nobody touched this window
    fits(asker)
    lead.get_by_role("link", name="Kept replies").click()
    expect(lead.get_by_text("16 x 25 x 1 inches, pleated.")).to_be_visible()
    fits(lead)
    next_time = window(3, 360)
    next_time.get_by_label("Your question").fill(question)
    next_time.get_by_role("button", name="Ask").click()
    expect(next_time.locator(".said")).to_contain_text("16 x 25 x 1 inches, pleated.")
    expect(next_time.get_by_text(f"Reply to: {question}")).to_be_visible()
    fits(next_time)
    admin.execute("delete from assist.question")
    admin.execute("delete from assist.lead")
    admin.commit()


@pytest.mark.parametrize("width", [360, 1100])
def test_the_pages_of_the_owner(browser, site, width, admin):
    page = browser.new_context(viewport={"width": width, "height": 800}, base_url=site).new_page()
    page.goto("/")
    page.get_by_label("Email").fill("owner@example.com")
    page.get_by_label("Password").fill("only for tests")
    page.get_by_role("button", name="Sign in").click()
    expect(page.get_by_role("heading", name="By branch")).to_be_visible()
    fits(page)
    for name in ("Questions", "Lead technicians"):
        page.get_by_role("link", name=name, exact=True).click()
        expect(page.get_by_role("heading", level=1)).to_be_visible()
        fits(page)
    page.get_by_label("Louisville").select_option(index=1)
    page.get_by_role("button", name="Save for Louisville").click()
    expect(page.get_by_text("Saved.")).to_be_visible()
    admin.execute("delete from assist.lead")
    admin.commit()


def test_the_pages_sign_in_and_fault_pass_the_check(browser, site):
    page = browser.new_page(viewport={"width": 360, "height": 740}, base_url=site)
    for path in ("/sign-in", "/nothing"):
        page.goto(path)
        fits(page)

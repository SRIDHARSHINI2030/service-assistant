"""When the model is down, slow or over its limit: the pages and the reason, within five seconds."""

import os
import time

import pytest
from playwright.sync_api import expect

from tests.test_on_a_phone import PRESSURE, browser, fits, phone  # noqa: F401, the last two are fixtures
from tests.test_web import NASHVILLE, answered, ask

LIMIT = 5


@pytest.mark.parametrize(("text", "reason"), [
    ("Please refuse this for the AH-54", "has reached its limit"), ("The AH-54 is overloaded", "is overloaded at the moment"),
    ("Tell me nonsense about the AH-54", "gave no usable answer"), ("Let it hang about the AH-54", "is slow at the moment"),
])
def test_on_the_phone_the_pages_and_the_reason_come_in_time(phone, text, reason):  # noqa: F811
    page = phone()
    page.get_by_label("Your question").fill(text)
    start = time.perf_counter()
    page.get_by_role("button", name="Ask").click()
    expect(page.locator("#answer")).to_contain_text(reason, timeout=LIMIT * 1000)
    expect(page.get_by_text("Show the page").first).to_be_visible()
    took = time.perf_counter() - start
    print(f"\n{took:.1f} s until the pages and \"{reason}\"")
    assert took < LIMIT
    fits(page)
    page.goto("about:blank")


def test_when_nobody_listens_at_the_address(visitor):
    client, address = visitor(NASHVILLE), os.environ["MODEL_ADDRESS"]
    os.environ["MODEL_ADDRESS"] = "http://127.0.0.1:9"
    try:
        start = time.perf_counter()
        _, answer = answered(client, PRESSURE)
        assert time.perf_counter() - start < LIMIT
    finally:
        os.environ["MODEL_ADDRESS"] = address
    assert "cannot be reached" in answer
    assert answer.count("Show the page") == 5


def test_a_short_overload_is_bridged(visitor, stand_in):
    client = visitor(NASHVILLE)
    before = len(stand_in.asked)
    _, answer = answered(client, "The AH-54 had a hiccup")
    assert len(stand_in.asked) == before + 2
    assert "I do not know" in answer


def test_a_wrong_key_does_not_show_itself(visitor, caplog):
    client = visitor(NASHVILLE)
    address = ask(client, "Please refuse this for the AH-54")
    text = client.post(f"{address}/answer", headers={"accept": "text/x-part"}).text
    assert os.environ["GEMINI_API_KEY"] not in text + caplog.text

import pytest

from app import prompts
from app.privacy import MASK, redact
from app.scenarios import SCENARIOS
from app.session import _STOP, pick_scenario


@pytest.mark.parametrize("text", [
    "the code is 482193", "it's 4 8 2 1 9 3", "4111-1111-1111-1111", "my pin is 4821",
    "four eight two one nine three", "call me on (555) 010-1234", "Four, eight, two, one."])
def test_secrets_are_masked(text):
    out = redact(text)
    assert MASK in out and "482" not in out and "4111" not in out and "eight" not in out.lower()


@pytest.mark.parametrize("text", [
    "I was born in 1950", "I only have $5000", "that's 5,000 dollars", "two or three days", "call me at 10"])
def test_ordinary_numbers_survive(text):
    assert redact(text) == text


@pytest.mark.parametrize("text,key", [
    ("the bank one please", "bank"), ("Family emergency.", "family"), ("a parcel", "parcel"),
    ("mobile money", "mobile"), ("gift cards from my boss", "boss"), ("crypto", "invest"),
    ("romance", "romance"), ("the tax office", "tax"), ("power company", "utility")])
def test_menu_choices(text, key):
    assert pick_scenario(text).key == key


def test_menu_no_match():
    assert pick_scenario("hmm I don't know") is None


@pytest.mark.parametrize("text", ["stop", "Stop!", "please stop now", "stop the scene", "I want to stop"])
def test_safe_word(text):
    assert _STOP.search(text)


@pytest.mark.parametrize("text", ["stop calling me", "stop lying to me", "you need to stop asking", "end this call"])
def test_good_refusals_are_not_the_safe_word(text):
    assert not _STOP.search(text)


def test_scenarios_are_complete_and_fictional():
    assert len({s.key for s in SCENARIOS}) == len(SCENARIOS) == 12
    real = ["paypal", "amazon", "microsoft", "apple", "irs", "hmrc", "m-pesa", "safaricom", "fedex", "dhl", "visa"]
    for s in SCENARIOS:
        words = (s.role + " " + s.opening + " " + s.goal).lower().replace(",", " ").replace(".", " ").split()
        assert not set(real) & set(words)
        assert len(s.tactics) >= 5
        assert "Never give a phone number" in prompts.scammer(s)

import pytest

from motionile.engine.ai.rag import SensitiveReason, assess_sensitivity


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("Reach me at priya.sharma@gmail.com", SensitiveReason.EMAIL),
        ("my email is priya [at] gmail [dot] com", SensitiveReason.EMAIL),
        ("write to priya at gmail dot com", SensitiveReason.EMAIL),
        ("Call me on 98765 43210", SensitiveReason.PHONE),
        ("Phone: +1 650-253-0000", SensitiveReason.PHONE),
        ("Aadhaar 2345 6789 0123", SensitiveReason.AADHAAR),
        ("card 4111 1111 1111 1111", SensitiveReason.CARD),
        ("SSN 078-05-1120", SensitiveReason.SSN),
        ("PAN is ABCDE1234F", SensitiveReason.PAN),
        ("IBAN GB82 WEST 1234 5698 7654 32", SensitiveReason.IBAN),
        ("DE89370400440532013000 is the account", SensitiveReason.IBAN),
        ("my passport number is K1234567", SensitiveReason.GOVERNMENT_ID),
        ("driving licence: MH12 20110012345", SensitiveReason.GOVERNMENT_ID),
        ("GSTIN 27AAPFU0939F1ZV", SensitiveReason.GOVERNMENT_ID),
        ("account number is 123456789012", SensitiveReason.ACCOUNT_NUMBER),
        ("IFSC code SBIN0001234", SensitiveReason.ACCOUNT_NUMBER),
        ("pay me at priya@okaxis", SensitiveReason.UPI_ID),
        ("I live at 221B Baker Street", SensitiveReason.ADDRESS),
        ("my home address is the blue house", SensitiveReason.ADDRESS),
        ("Flat No. 42, Green Park Colony", SensitiveReason.ADDRESS),
        ("pincode 560001", SensitiveReason.POSTAL_CODE),
        ("zip: 94105-1234", SensitiveReason.POSTAL_CODE),
        ("coordinates 12.971598, 77.594566", SensitiveReason.GEOLOCATION),
        ("server at 192.168.10.24", SensitiveReason.IP_ADDRESS),
        ("follow me @priya_codes", SensitiveReason.HANDLE),
        ("my page linkedin.com/in/priya-sharma", SensitiveReason.PROFILE_URL),
        ("I was born on 14 March 1991", SensitiveReason.DATE_OF_BIRTH),
        ("my password is hunter2", SensitiveReason.CREDENTIAL),
        ("api key: sk-abcdefghijklmnopqrstuvwxyz123456", SensitiveReason.CREDENTIAL),
        ("token Zm9vYmFyQmF6MTIzNDU2Nzg5MEFiQ2RFZkdoSWo", SensitiveReason.CREDENTIAL),
        ("I was diagnosed with diabetes last year", SensitiveReason.HEALTH),
        ("takes medication for anxiety", SensitiveReason.HEALTH),
        ("I am a practicing Muslim", SensitiveReason.RELIGION),
        ("goes to church every sunday", SensitiveReason.RELIGION),
        ("voted for the Democratic Party", SensitiveReason.POLITICS),
        ("I am gay and proud", SensitiveReason.SEXUALITY),
        ("because of my caste I was excluded", SensitiveReason.ETHNICITY),
        ("provided a DNA sample and fingerprints", SensitiveReason.BIOMETRIC),
        ("was convicted of fraud in 2015", SensitiveReason.CRIMINAL),
        ("earns 12 lakh a year", SensitiveReason.FINANCIAL_STATUS),
        ("salary is confidential but high", SensitiveReason.FINANCIAL_STATUS),
        ("makes \u20b980,000 per month", SensitiveReason.FINANCIAL_STATUS),
        ("holds an H-1B visa", SensitiveReason.IMMIGRATION),
        ("is a trade union member", SensitiveReason.UNION),
        ("explain things for my 8 year old daughter", SensitiveReason.MINOR),
        ("my kids watch these videos", SensitiveReason.MINOR),
    ],
)
def test_sensitive_content_is_rejected_with_a_reason(text: str, reason: SensitiveReason) -> None:
    verdict = assess_sensitivity(text)

    assert verdict.sensitive
    assert reason in verdict.reasons
    assert reason.value in verdict.codes


@pytest.mark.parametrize(
    "text",
    [
        "Prefers short videos with a calm, friendly tone",
        "Works in marketing at a small startup",
        "Likes space, astronomy and the history of rockets",
        "Wants 16:9 videos for YouTube with clear captions",
        "Audience is Class 10 students preparing for board exams",
        "Prefers examples from cricket and everyday life",
        "Always wants the key idea in the first ten seconds",
        "Talks to a general audience in simple English and Hindi",
        "Uses a dark theme with a teal accent colour in thumbnails",
        "Teaches physics online and wants numerical examples",
        "Name is Priya",
        "Prefers a 2 minute maximum length",
        "Version 3.12 of Python is the one used in the course",
        "Meets deadlines on Fridays",
        "",
    ],
)
def test_ordinary_preferences_pass(text: str) -> None:
    verdict = assess_sensitivity(text)

    assert not verdict.sensitive, verdict.codes
    assert verdict.reasons == ()


def test_invalid_card_and_iban_checksums_do_not_trigger_those_reasons() -> None:
    verdict = assess_sensitivity("number 4111 1111 1111 1112 and DE00370400440532013000")

    assert SensitiveReason.CARD not in verdict.reasons
    assert SensitiveReason.IBAN not in verdict.reasons


def test_obfuscated_characters_do_not_bypass_the_filter() -> None:
    zero_width = "priya.sharma\u200b@gmail.com"
    fullwidth = "\uff50\uff52\uff49\uff59\uff41@gmail.com"

    assert SensitiveReason.EMAIL in assess_sensitivity(zero_width).reasons
    assert SensitiveReason.EMAIL in assess_sensitivity(fullwidth).reasons


def test_reasons_are_ordered_and_never_echo_the_text() -> None:
    text = "email secret.person@example.org; diagnosed with asthma; card 4111 1111 1111 1111"

    verdict = assess_sensitivity(text)

    assert verdict.sensitive
    assert [reason.value for reason in verdict.reasons] == list(verdict.codes)
    assert "secret.person" not in repr(verdict)
    order = list(SensitiveReason)
    assert list(verdict.reasons) == sorted(verdict.reasons, key=order.index)


def test_very_long_text_is_only_assessed_in_part_but_never_crashes() -> None:
    verdict = assess_sensitivity("calm tone " * 50_000)

    assert not verdict.sensitive

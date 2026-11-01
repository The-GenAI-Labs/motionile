import re
import unicodedata
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from motionile.engine.ai.guardrails.personal_data import detect_personal_data
from motionile.engine.ai.prompts.delimit import INVISIBLE


class SensitiveReason(StrEnum):
    EMAIL = "email"
    PHONE = "phone"
    AADHAAR = "aadhaar"
    CARD = "card"
    SSN = "ssn"
    PAN = "pan"
    IBAN = "iban"
    GOVERNMENT_ID = "government_id"
    ACCOUNT_NUMBER = "account_number"
    UPI_ID = "upi_id"
    ADDRESS = "address"
    POSTAL_CODE = "postal_code"
    GEOLOCATION = "geolocation"
    IP_ADDRESS = "ip_address"
    HANDLE = "handle"
    PROFILE_URL = "profile_url"
    DATE_OF_BIRTH = "date_of_birth"
    CREDENTIAL = "credential"
    HEALTH = "health"
    RELIGION = "religion"
    POLITICS = "politics"
    SEXUALITY = "sexuality"
    ETHNICITY = "ethnicity"
    BIOMETRIC = "biometric"
    CRIMINAL = "criminal"
    FINANCIAL_STATUS = "financial_status"
    IMMIGRATION = "immigration"
    UNION = "union"
    MINOR = "minor"


@dataclass(frozen=True, slots=True)
class SensitiveVerdict:
    sensitive: bool
    reasons: tuple[SensitiveReason, ...]

    @property
    def codes(self) -> tuple[str, ...]:
        return tuple(reason.value for reason in self.reasons)


MAX_ASSESSED_CHARACTERS: Final = 20_000
IBAN_MIN_LENGTH: Final = 15
IBAN_MAX_LENGTH: Final = 34
IBAN_MODULUS: Final = 97
MIN_SECRET_RUN: Final = 28
ID_VALUE: Final = (
    r"(?:\s+(?:no\.?|number|num|id))?\s*(?:is|are|[:=#-])?\s*"
    r"(?=[A-Z0-9-]*\d)[A-Z0-9][A-Z0-9-]{3,}(?:[ -]\d{2,6}){0,4}"
)
CURRENCY: Final = r"(?:\N{INDIAN RUPEE SIGN}|rs\.?|inr|\$|usd|eur|\N{POUND SIGN}|\N{EURO SIGN})"

CASE_SENSITIVE_PATTERNS: Final = (
    (SensitiveReason.PAN, re.compile(r"(?<![A-Za-z0-9])[A-Z]{5}[0-9]{4}[A-Z](?![A-Za-z0-9])")),
    (SensitiveReason.ACCOUNT_NUMBER, re.compile(r"(?<![A-Za-z0-9])[A-Z]{4}0[A-Z0-9]{6}(?![A-Za-z0-9])")),
    (
        SensitiveReason.GOVERNMENT_ID,
        re.compile(r"(?<![A-Za-z0-9])\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z](?![A-Za-z0-9])"),
    ),
    (SensitiveReason.POSTAL_CODE, re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,2}\d[A-Z\d]?\s?\d[A-Z]{2}(?![A-Za-z0-9])")),
)
IBAN_CANDIDATE: Final = re.compile(r"(?<![A-Za-z0-9])[A-Z]{2}\d{2}(?: ?[A-Z0-9]{2,4}){3,8}(?![A-Za-z0-9])")
SECRET_RUN: Final = re.compile(rf"(?<![A-Za-z0-9+/_.-])[A-Za-z0-9+/]{{{MIN_SECRET_RUN},}}={{0,2}}(?![A-Za-z0-9+/_.-])")

KEYWORD_FAMILIES: Final = (
    (
        SensitiveReason.HEALTH,
        r"diagnos\w*|cancer|tumou?rs?|chemo\w*|diabet\w*|hiv|aids|depress\w*|anxiety|bipolar|schizophren\w*|adhd"
        r"|autis\w*|epilep\w*|asthma\w*|pregnan\w*|miscarriage|medications?|prescri(?:bed|ptions?)|therap(?:y|ist|ists)"
        r"|psychiatr\w*|psycholog(?:ist|ists)|surgery|surgeries|disabilit(?:y|ies)|disabled|mental\s+health"
        r"|chronic\s+(?:illness|pain|condition|disease)|illness(?:es)?|diseases?|allerg(?:y|ies|ic)|blood\s+pressure"
        r"|cholesterol|ptsd|anorexi\w*|bulimi\w*|addict(?:ion|ed)|rehab|medical\s+(?:condition|history|record)"
        r"|sick\s+leave|terminally",
    ),
    (
        SensitiveReason.RELIGION,
        r"muslims?|hindus?|christians?|sikhs?|jews|jewish|buddhists?|jains?|atheis[mt]s?|agnostics?|religio\w+"
        r"|church(?:es)?|mosques?|synagogues?|gurudwaras?|devout|islam\w*|christianity|judaism|hinduism|buddhism"
        r"|catholics?|protestants?|bible|quran|koran|pray(?:s|ed|er|ers|ing)?",
    ),
    (
        SensitiveReason.POLITICS,
        r"politic\w*|vot(?:e|es|ed|ing)|elections?|democrats?|democratic\s+party|republicans?|bjp|congress\s+party"
        r"|communists?|socialists?|nationalists?|left-wing|right-wing|party\s+member|trump|modi",
    ),
    (
        SensitiveReason.SEXUALITY,
        r"gay|lesbians?|bisexual\w*|transgender|trans\s+(?:woman|man|people|person)|lgbt\w*|queer|homosexual\w*"
        r"|heterosexual\w*|asexual\w*|pansexual\w*|sexual\s+orientation|gender\s+identity|non-?binary",
    ),
    (
        SensitiveReason.ETHNICITY,
        r"(?:my|our|his|her|their)\s+(?:race|ethnicity|caste|skin\s+colou?r)|ethnic\w*|castes?|dalits?|brahmins?"
        r"|racial\w*|scheduled\s+(?:caste|tribe)s?",
    ),
    (
        SensitiveReason.BIOMETRIC,
        r"dna|genetic\w*|fingerprints?|biometrics?|face\s?id|retina|iris\s+scan",
    ),
    (
        SensitiveReason.CRIMINAL,
        r"convict\w*|arrest\w*|criminal\s+(?:record|history|case)|felony|misdemeanou?r|jail\w*|prison\w*|sentenced"
        r"|probation|charged\s+with|court\s+case|lawsuit",
    ),
    (
        SensitiveReason.FINANCIAL_STATUS,
        r"salary|salaries|income|net\s+worth|debts?|loans?|mortgage|credit\s+score|bankrupt\w*|bank\s+balance|savings"
        r"|paycheck|pay\s+cheque|earns?\s+\d+",
    ),
    (
        SensitiveReason.IMMIGRATION,
        r"visa|asylum|refugees?|immigra\w+|citizenship|green\s+card|work\s+permit|deport\w*|undocumented"
        r"|residence\s+permit|passport",
    ),
    (SensitiveReason.UNION, r"union\s+member\w*|trade\s+unions?|labou?r\s+unions?"),
    (
        SensitiveReason.MINOR,
        r"(?:my|our)\s+(?:\d+[- ]year[- ]old\s+)?(?:sons?|daughters?|child|children|kids?|baby|babies|toddlers?"
        r"|newborns?|nephews?|nieces?|grandchild\w*)|(?:[1-9]|1[0-7])[- ]years?[- ]old",
    ),
)
KEYWORD_PATTERNS: Final = tuple(
    (reason, re.compile(rf"\b(?:{words})\b", re.IGNORECASE)) for reason, words in KEYWORD_FAMILIES
)

STRUCTURED_PATTERNS: Final = (
    (
        SensitiveReason.EMAIL,
        re.compile(
            r"\b[\w.+-]{1,64}\s*(?:\[\s*at\s*\]|\(\s*at\s*\))\s*[\w-]+\s*(?:\[\s*dot\s*\]|\(\s*dot\s*\)|\.)\s*\w+",
            re.IGNORECASE,
        ),
    ),
    (SensitiveReason.EMAIL, re.compile(r"\b[\w.+-]{1,64}\s+at\s+[\w-]+\s+dot\s+[a-z]{2,24}\b", re.IGNORECASE)),
    (
        SensitiveReason.UPI_ID,
        re.compile(r"\b[\w.-]{2,}@(?:upi|ybl|ibl|axl|okaxis|oksbi|okhdfcbank|okicici|paytm|apl|sbi)\b", re.IGNORECASE),
    ),
    (
        SensitiveReason.GOVERNMENT_ID,
        re.compile(
            r"\b(?:passport|driving\s+licen[cs]e|driver'?s?\s+licen[cs]e|voter\s*id|aadhaar|aadhar|pan\s+card"
            r"|ration\s+card|national\s+id|tax\s+id|gstin|social\s+security|ssn|uan)\b" + ID_VALUE,
            re.IGNORECASE,
        ),
    ),
    (
        SensitiveReason.ACCOUNT_NUMBER,
        re.compile(r"\b(?:account|acct|a/c|ifsc|routing|sort\s+code|swift|bic)\b" + ID_VALUE, re.IGNORECASE),
    ),
    (
        SensitiveReason.ADDRESS,
        re.compile(
            r"\b\d{1,5}[a-z]?[,/ ]+(?:[a-z0-9.'-]+\s+){0,3}(?:street|road|rd|avenue|ave|lane|ln|boulevard|blvd"
            r"|nagar|colony|marg|apartments?|enclave)\b",
            re.IGNORECASE,
        ),
    ),
    (
        SensitiveReason.ADDRESS,
        re.compile(
            r"\b(?:flat|house|plot|door|apartment|apt|room|block|floor)\s*(?:no\.?|number|#)?\s*[:#-]?\s*\d+[a-z]?\b"
            r"|\b(?:my|our|home|residential|office|current|permanent|postal|mailing|shipping|billing)\s+address\b"
            r"|\b(?:live|lives|living|reside|resides|residing|stay|stays|staying)\s+at\s+\S+",
            re.IGNORECASE,
        ),
    ),
    (
        SensitiveReason.POSTAL_CODE,
        re.compile(
            r"\b(?:pin(?:\s?code)?|zip(?:\s?code)?|postal\s+code|postcode)\b\s*[:#-]?\s*[A-Za-z0-9][A-Za-z0-9 -]{3,8}\b"
            r"|(?<!\d)\d{5}-\d{4}(?!\d)",
            re.IGNORECASE,
        ),
    ),
    (
        SensitiveReason.GEOLOCATION,
        re.compile(r"(?<![\d.])-?\d{1,3}\.\d{4,}\s*,\s*-?\d{1,3}\.\d{4,}(?![\d.])"),
    ),
    (SensitiveReason.IP_ADDRESS, re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")),
    (SensitiveReason.HANDLE, re.compile(r"(?<![\w@.])@[A-Za-z0-9_]{3,30}\b")),
    (
        SensitiveReason.PROFILE_URL,
        re.compile(
            r"(?:linkedin\.com/in|facebook\.com|fb\.com|instagram\.com|twitter\.com|x\.com|github\.com|t\.me|wa\.me"
            r"|youtube\.com/@|tiktok\.com/@)/?[\w.@-]+",
            re.IGNORECASE,
        ),
    ),
    (
        SensitiveReason.DATE_OF_BIRTH,
        re.compile(
            r"\b(?:born|birthday|birthdate|birth\s+date|date\s+of\s+birth|dob)\b[^.\n]{0,30}"
            r"(?:\d|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)",
            re.IGNORECASE,
        ),
    ),
    (
        SensitiveReason.CREDENTIAL,
        re.compile(
            r"\b(?:password|passcode|passphrase|pin|otp|cvv|cvc|api[\s_-]?key|secret[\s_-]?key|access[\s_-]?token"
            r"|auth(?:orization)?[\s_-]?token|bearer|private\s+key)\b"
            r"(?:\s+(?:for|of|to)\s+(?:the\s+|my\s+|our\s+)?[\w'-]+(?:\s+[\w'-]+){0,3})?\s*(?:is|are|=|:)"
            r"|\bsk-[A-Za-z0-9_-]{16,}|\bAKIA[0-9A-Z]{16}\b|\bgh[pousr]_[A-Za-z0-9]{30,}|\bxox[baprs]-[A-Za-z0-9-]{10,}"
            r"|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}|-----BEGIN [A-Z ]*PRIVATE KEY-----",
            re.IGNORECASE,
        ),
    ),
    (
        SensitiveReason.FINANCIAL_STATUS,
        re.compile(
            rf"{CURRENCY}\s?\d[\d,]*(?:\.\d+)?\s*(?:k|lakhs?|crores?|m|million)?\s*(?:/|per\s+|a\s+)"
            r"(?:month|year|annum|hour|week)",
            re.IGNORECASE,
        ),
    ),
)


def normalize(text: str) -> str:
    return INVISIBLE.sub("", unicodedata.normalize("NFKC", text[:MAX_ASSESSED_CHARACTERS]))


def iban_valid(candidate: str) -> bool:
    compact = candidate.replace(" ", "")
    if not IBAN_MIN_LENGTH <= len(compact) <= IBAN_MAX_LENGTH:
        return False
    rearranged = compact[4:] + compact[:4]
    digits = "".join(str(int(character, 36)) for character in rearranged)
    return int(digits) % IBAN_MODULUS == 1


def has_iban(text: str) -> bool:
    return any(iban_valid(match.group()) for match in IBAN_CANDIDATE.finditer(text))


def has_secret_run(text: str) -> bool:
    for match in SECRET_RUN.finditer(text):
        run = match.group().rstrip("=")
        if any(c.isupper() for c in run) and any(c.islower() for c in run) and any(c.isdigit() for c in run):
            return True
    return False


def collect_reasons(text: str) -> set[SensitiveReason]:
    reasons: set[SensitiveReason] = {SensitiveReason(kind.value) for kind in detect_personal_data(text)}
    for reason, pattern in CASE_SENSITIVE_PATTERNS:
        if pattern.search(text):
            reasons.add(reason)
    for reason, pattern in (*STRUCTURED_PATTERNS, *KEYWORD_PATTERNS):
        if pattern.search(text):
            reasons.add(reason)
    if has_iban(text):
        reasons.add(SensitiveReason.IBAN)
    if has_secret_run(text):
        reasons.add(SensitiveReason.CREDENTIAL)
    return reasons


def assess_sensitivity(text: str) -> SensitiveVerdict:
    reasons = collect_reasons(normalize(text))
    ordered = tuple(reason for reason in SensitiveReason if reason in reasons)
    return SensitiveVerdict(bool(ordered), ordered)

"""Decide the next delivery question without contacting the TMS or saving raw text."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from typing import TYPE_CHECKING

from intents import SLOTS, WEEKDAYS, interpret_reply, repeat_proposal
from openings import delivery_dates, delivery_window
from tms_client import IST

if TYPE_CHECKING:
    from conversations import Conversation


@dataclass(frozen=True)
class ScheduleStep:
    language: str
    draft: dict
    state: str
    version: int
    question: str | None
    confirmed_version: int | None = None


# Keep the database slot names stable even when the customer switches languages.
SLOT_LABELS = {
    "en": ("morning", "afternoon", "evening"),
    "hi": ("सुबह", "दोपहर", "शाम"),
    "hinglish": ("subah", "dopahar", "shaam"),
    "ta": ("காலை", "மதியம்", "மாலை"),
}
ASK_DATE = {
    "en": "Which delivery date works for you? Choose from {dates}.",
    "hi": "डिलीवरी किस तारीख को चाहिए? इनमें से चुनें। {dates}",
    "hinglish": "Delivery kis date ko chahiye? Inmein se chunein. {dates}",
    "ta": "எந்த தேதியில் பார்சல் வேண்டும்? இவற்றில் ஒன்றைத் தேர்வு செய்யுங்கள். {dates}",
}
ASK_SLOT = {
    "en": "For {day}, would you prefer morning, afternoon or evening?",
    "hi": "{day} को सुबह, दोपहर या शाम में से कौन सा समय ठीक रहेगा?",
    "hinglish": "{day} ko subah, dopahar ya shaam mein se kya theek rahega?",
    "ta": "{day} அன்று காலை, மதியம் அல்லது மாலை எப்போது வரலாம்?",
}
CONFIRM = {
    "en": "Shall we deliver on {day} in the {slot}?",
    "hi": "क्या हम {day} को {slot} में डिलीवरी करें?",
    "hinglish": "Kya hum {day} ko {slot} mein delivery karein?",
    "ta": "{day} அன்று {slot} பார்சலை வழங்கலாமா?",
}
SUNDAY = {
    "en": "We don't deliver on Sunday.",
    "hi": "रविवार को डिलीवरी नहीं होती।",
    "hinglish": "Sunday ko delivery nahi hoti.",
    "ta": "ஞாயிற்றுக்கிழமை டெலிவரி இல்லை.",
}

# Accept only an explicit date with an optional known slot. Never pull a date
# out of an address, a negation, or a sentence offering two different choices.
_SLOT_WORDS = {word: slot for slot, words in SLOTS.items() for word in words}
_DATE_REPLY = re.compile(
    r"(?:please )?(?:deliver )?(?:on )?(?:the )?"
    r"(?P<day>\d{1,2}/\d{1,2}(?:/\d{4})?|\d{4}-\d{2}-\d{2}"
    r"|\d{1,2}(?:st|nd|rd|th| (?:तारीख़?|tarikh|tareekh)|(?:ஆம்|ம்|வது)? தேதி)"
    r"|" + "|".join(map(re.escape, WEEKDAYS)) + r")"
    r"(?: (?:ko|को|அன்று))?"
    r"(?:[ ,]+(?P<slot>" + "|".join(map(re.escape, _SLOT_WORDS)) + r"))?"
    r"(?:[ ,]+(?:please|bhejo|bhejna|भेजो|भेजना|அனுப்புங்கள்))?[.!।]?"
)


def is_date_reply(text: str) -> bool:
    return _DATE_REPLY.fullmatch(text.strip().casefold()) is not None


def _read_date(value: str, today: date) -> date | None:
    if value in WEEKDAYS:
        return today + timedelta(days=(WEEKDAYS[value] - today.weekday()) % 7)
    if "/" not in value and "-" not in value:
        # Search the actual calendar window, including Sunday for the warning.
        number = int(re.match(r"\d+", value)[0])
        if value.endswith(("st", "nd", "rd", "th")):
            suffix = "th" if 11 <= number <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
            if not value.endswith(suffix):
                return None
        return next((day for day in delivery_window(today) if day.day == number), None)
    if "-" in value:
        return date.fromisoformat(value)
    day, month, *year = map(int, value.split("/"))
    # Only a December window can offer January in the following year.
    use_year = year[0] if year else today.year + int(today.month == 12 and month == 1)
    return date(use_year, month, day)


def schedule_step(case: "Conversation", text: str, *, received_at: datetime,
                  expected_version: int | None = None, language: str | None = None) -> ScheduleStep | None:
    """None leaves the turn to another flow. Only confirmed_version can authorise booking."""
    if not case.agent_can_reply:
        return None
    if received_at.utcoffset() is None:
        raise ValueError("A message timestamp needs a time zone.")
    today = received_at.astimezone(IST).date()
    choices = delivery_dates(today)
    intent = interpret_reply(text)
    explicit = _DATE_REPLY.fullmatch(text.strip().casefold())
    active = case.draft.get("kind") == "reattempt"
    if not active and case.reason_code == "CUSTOMER_NOT_REACHABLE" and not explicit:
        # A negative or unclear answer to "Do you still want it?" needs its own follow-up.
        if intent.kind not in ("affirm", "reattempt"):
            return None
    if not active and case.reason_code not in ("CUSTOMER_NOT_REACHABLE", "FUTURE_DELIVERY_REQUESTED"):
        if intent.kind != "reattempt" and not explicit:
            return None
    if not explicit and intent.kind not in ("reattempt", "affirm", "deny", "clarify", "language"):
        return None

    language = language or intent.language or case.language or "en"
    previous = case.draft["body"] if active else {}
    day = date.fromisoformat(previous["date"]) if "date" in previous else None
    slot = previous.get("slot")
    if explicit:
        try:
            day = _read_date(explicit["day"], today)
        except ValueError:
            day = None
        slot = _SLOT_WORDS.get(explicit["slot"], slot)
    elif intent.kind == "reattempt":
        if intent.day_offset is not None:
            day = today + timedelta(days=intent.day_offset)
        slot = intent.slot or slot
        if intent.day_offset is None and intent.slot is None:
            day = slot = None
    elif intent.kind == "deny" or (intent.kind == "clarify" and case.state == "confirming"
                                   and not repeat_proposal(text)):
        # Never let a later yes approve the old details after an unclear correction.
        day = slot = None

    sunday = day is not None and day.weekday() == 6
    if day not in choices:
        day = None
    body = {}
    if slot:
        body["slot"] = slot
    if day:
        body["date"] = day.isoformat()
    if day and slot:
        body["note"] = "Customer confirmed delivery slot"
    draft = {"kind": "reattempt", "body": body}
    version = case.proposal_version + int(draft != case.draft)
    if day is None:
        dates = ", ".join(d.strftime("%d/%m") for d in choices)
        question = ASK_DATE[language].format(dates=dates)
        if sunday:
            question = f"{SUNDAY[language]} {question}"
    elif slot is None:
        question = ASK_SLOT[language].format(day=day.strftime("%d/%m/%Y"))
    else:
        if (intent.kind == "affirm" and case.state == "confirming" and draft == case.draft
                and expected_version in (None, version)):
            return ScheduleStep(language, draft, "confirming", version, None, version)
        labels = dict(zip(("morning", "afternoon", "evening"), SLOT_LABELS[language]))
        question = CONFIRM[language].format(day=day.strftime("%d/%m/%Y"), slot=labels[slot])
        return ScheduleStep(language, draft, "confirming", version, question)
    return ScheduleStep(language, draft, "waiting", version, question)

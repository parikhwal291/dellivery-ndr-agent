"""Fail closed. Never log the original message or use history as a model prompt."""
from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class Protected:
    history: str
    model_text: str | None = None


# Only reconstructed, reviewed delivery phrases can leave the application.
# Unknown words may be names, places or other private details.
_REVIEWED = re.compile(
    r"next (?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|"
    r"(?:today|tomorrow) (?:morning|afternoon|evening)|"
    r"(?:kal|aaj|parso) mat bhejna|(?:कल|आज|परसों) मत भेजना|"
    r"(?:நாளை|இன்று) வேண்டாம்"
)
_ADDRESS_WORDS = {
    "address", "flat", "house", "road", "street", "landmark", "building", "ghar",
    "gali", "pata", "मकान", "पता", "गली", "सड़क", "முகவரி", "தெரு", "வீடு",
}


# Only a complete timing question can produce these fixed labels. No captured
# words, punctuation, conversation history or shipment details leave this step.
_TIMES = {
    "LATER": r"(?:a little |a bit )?later|(?:थोड़ी )?देर (?:से|बाद)|(?:thoda )?late|(?:கொஞ்சம் )?தாமதமாக",
    "AFTER_LUNCH": r"after lunch|खाने के बाद|lunch ke baad|சாப்பிட்ட பிறகு",
    "NEXT_WEEK": r"next week|अगले हफ्ते|அடுத்த வாரம்",
}
_ARRIVAL = re.compile(
    r"(?:(?:can|could|would) you (?:please )?(?:come|deliver) (?P<after>.+)|"
    r"(?P<before>.+) (?:आ सकते हैं|आ सकते हो|aa sakte ho|வர முடியுமா))"
)
_FLEXIBLE = re.compile(
    r"(?:any time|anytime) (?P<after>.+) (?:is fine|works)|"
    r"(?P<before>.+) (?:कभी भी ठीक है|kabhi bhi chalega|எப்போது வந்தாலும் சரி)"
)

# A number may leave only in a complete delivery-time request whose grammar
# identifies it as a day of the month or an hour with an explicit AM/PM cue.
_CLOCK_REQUESTS = (
    (re.compile(r"(?:can|could|would) you (?:please )?(?:come|deliver) on (?:the )?"
                r"(?P<day>\d{1,2})(?P<ordinal>st|nd|rd|th)? (?:at|around) "
                r"(?P<hour>\d{1,2}) ?(?P<period>am|pm)"), None),
    (re.compile(r"(?P<day>\d{1,2}) (?:tareekh|tarikh) ko (?:around )?"
                r"(?P<hour>\d{1,2}) ?(?P<period>am|pm) aa sakte ho"), None),
    (re.compile(r"(?P<day>\d{1,2}) तारीख को (?:करीब )?(?P<period>सुबह|शाम) "
                r"(?P<hour>\d{1,2}) बजे आ सकते हैं"), {"सुबह": "am", "शाम": "pm"}),
    (re.compile(r"(?P<day>\d{1,2})(?:ஆம்|ம்|வது)? தேதி (?P<period>காலை|மாலை) "
                r"(?P<hour>\d{1,2}) மணிக்கு வர முடியுமா"), {"காலை": "am", "மாலை": "pm"}),
)
_CLOCK_SIGNAL = re.compile(r"DAY (0[1-9]|[12][0-9]|3[01]) AT ([01][0-9]|2[0-3]):00")


def clock_signal(signal: str):
    match = _CLOCK_SIGNAL.fullmatch(signal)
    return tuple(map(int, match.groups())) if match else None


def _clock_request(clean: str) -> str | None:
    for pattern, periods in _CLOCK_REQUESTS:
        match = pattern.fullmatch(clean.removesuffix("?").removesuffix("।"))
        if not match:
            continue
        day, hour = int(match["day"]), int(match["hour"])
        period = periods[match["period"]] if periods else match["period"]
        suffix = "th" if 11 <= day <= 13 else {1: "st", 2: "nd", 3: "rd"}.get(day % 10, "th")
        if not 1 <= day <= 31 or not 1 <= hour <= 12 or match.groupdict().get("ordinal") not in (None, suffix):
            return None
        hour = hour % 12 + (12 if period == "pm" else 0)
        return f"DAY {day:02d} AT {hour:02d}:00"
    return None


def _normalize_tracking(text: str) -> str:
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)


def approved_signal(signal: str) -> bool:
    return isinstance(signal, str) and (bool(_REVIEWED.fullmatch(signal) or clock_signal(signal)) or signal in {
        f"{label} {time}" for label in ("REQUEST ARRIVAL", "FLEXIBLE") for time in _TIMES
    })


def _timing_labels(clean: str) -> str | None:
    for pattern, label in ((_ARRIVAL, "REQUEST ARRIVAL"), (_FLEXIBLE, "FLEXIBLE")):
        match = pattern.fullmatch(clean.removesuffix("?") if pattern is _ARRIVAL else clean)
        if match:
            time = match["before"] or match["after"]
            for concept, reviewed in _TIMES.items():
                if re.fullmatch(reviewed, time):
                    return f"{label} {concept}"
    return None


def protect(text: str, *, awb: str, name: str = "", address_context: bool = False) -> Protected:
    """Redact the entire turn on any doubt, including mixed private and public content."""
    clean = unicodedata.normalize("NFKC", text).casefold().strip()
    if address_context or _ADDRESS_WORDS.intersection(re.split(r"[\s,.:]+", clean)):
        return Protected("[ADDRESS]")
    tracking = unicodedata.normalize("NFKC", awb).casefold().strip()
    if not tracking:
        return Protected("[WITHHELD]")
    if _normalize_tracking(tracking) in _normalize_tracking(clean):
        return Protected("[TRACKING_ID]")
    if any(part in clean for part in unicodedata.normalize("NFKC", name).casefold().split()):
        return Protected("[NAME]")
    digits = sum(char.isnumeric() for char in clean)
    if digits:
        return Protected("[PINCODE]" if digits == 6 else "[PHONE]" if digits >= 10 else "[WITHHELD]",
                         _clock_request(clean))
    if _REVIEWED.fullmatch(clean):
        return Protected(clean, clean)
    return Protected("[WITHHELD]", _timing_labels(clean))

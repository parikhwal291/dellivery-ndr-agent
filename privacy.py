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


def approved_signal(signal: str) -> bool:
    return isinstance(signal, str) and (bool(_REVIEWED.fullmatch(signal)) or signal in {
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
    if tracking in clean:
        return Protected("[TRACKING_ID]")
    if any(part in clean for part in unicodedata.normalize("NFKC", name).casefold().split()):
        return Protected("[NAME]")
    digits = sum(char.isnumeric() for char in clean)
    if digits:
        return Protected("[PINCODE]" if digits == 6 else "[PHONE]" if digits >= 10 else "[WITHHELD]")
    if _REVIEWED.fullmatch(clean):
        return Protected(clean, clean)
    return Protected("[WITHHELD]", _timing_labels(clean))

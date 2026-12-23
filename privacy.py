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
    return Protected("[WITHHELD]")

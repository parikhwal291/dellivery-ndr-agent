"""Collect delivery fields locally. Only the customer's private confirmation shows the address."""
from dataclasses import dataclass, field
import re

from psycopg.types.json import Jsonb

from intents import interpret_reply, repeat_proposal
from tms_client import TMSError


FIELDS = ("line1", "landmark", "city", "pincode")
PROMPTS = {
    "en": {
        "line1": "What is the house or flat number and street?",
        "landmark": "What nearby landmark should the courier look for?",
        "city": "Which city is this address in?",
        "pincode": "Please send the six-digit delivery pincode.",
        "unsupported": "We can't deliver to that pincode. Can you give another one?",
        "retry": "I couldn't check that pincode. Please send it again so I can retry.",
        "correct": "Which part of the address should I correct?",
        "confirm": "Should I update the address to {address}?",
    },
    "hi": {
        "line1": "मकान या फ्लैट नंबर और गली का नाम बताइए।",
        "landmark": "पास की कोई पहचान वाली जगह बताइए।",
        "city": "यह पता किस शहर में है?",
        "pincode": "कृपया छह अंकों का पिनकोड भेजें।",
        "unsupported": "इस पिनकोड पर डिलीवरी नहीं होती। कोई और पिनकोड बताइए।",
        "retry": "पिनकोड की जाँच नहीं हो सकी। कृपया फिर से भेजें।",
        "correct": "पते में क्या बदलना है?",
        "confirm": "क्या मैं यह पता दर्ज करूँ? {address}",
    },
    "hinglish": {
        "line1": "House ya flat number aur street ka naam bataiye.",
        "landmark": "Paas ka koi landmark bataiye.",
        "city": "Yeh address kis city mein hai?",
        "pincode": "Please chhe digit ka pincode bhejiye.",
        "unsupported": "Is pincode par delivery nahi hoti. Koi aur pincode bataiye.",
        "retry": "Pincode check nahi ho paaya. Please phir se bhejiye.",
        "correct": "Address mein kya badalna hai?",
        "confirm": "Kya main yeh address update karoon? {address}",
    },
    "ta": {
        "line1": "வீட்டு எண் மற்றும் தெருப் பெயரைச் சொல்லுங்கள்.",
        "landmark": "அருகிலுள்ள அடையாளம் என்ன?",
        "city": "இது எந்த நகரத்தில் உள்ளது?",
        "pincode": "ஆறு இலக்க அஞ்சல் குறியீட்டை அனுப்புங்கள்.",
        "unsupported": "இந்த அஞ்சல் குறியீட்டில் டெலிவரி இல்லை. வேறு குறியீடு சொல்ல முடியுமா?",
        "retry": "அஞ்சல் குறியீட்டைச் சரிபார்க்க முடியவில்லை. மீண்டும் அனுப்புங்கள்.",
        "correct": "முகவரியில் எதை மாற்ற வேண்டும்?",
        "confirm": "இந்த முகவரியைப் பதிவு செய்யலாமா? {address}",
    },
}

# Labels and boundaries matter: an address line may itself contain several commas.
_LINE_PREFIX = re.compile(
    r"^(?:.*?(?:full address|new address|address is|address:|it is|पता है|முகவரி:)\s*[:.-]?\s*|"
    r".*?[.।]\s*(?=[^,]*\d))", re.I)
_PIN = re.compile(r"(?<!\d)([0-9]{5,6})(?!\d)")
_PIN_LABEL = re.compile(r"(?:pin(?:\s*code)?|पिन\s*कोड|பின்கோடு|அஞ்சல் குறியீடு)\s*[:=-]?\s*$", re.I)
_CITY = re.compile(r"^(?:city|shehar|शहर|நகரம்)\s*(?:is\s+|[:=-]\s*|\s+)(.+)$", re.I)
_LANDMARK = re.compile(r"^(?:near|landmark|पास में|அடையாளம்)\s*[:=-]?\s+(.+)$", re.I)
_NEAR = re.compile(r"^(.+?)\s+(?:ke paas|के पास|அருகில்)$", re.I)


def initial_address(row):
    """Keep only structured fields for this failed delivery. Recollect the suspect field."""
    if row.get("reason_code") != "ADDRESS_ISSUE":
        return {}
    source = row.get("address") or {}
    body = {k: str(source[k]).strip() for k in FIELDS if source.get(k)}
    missing = {
        "pincode mismatch": "pincode",
        "could not locate, landmark needed": "landmark",
        "address incomplete, house number missing": "line1",
    }.get((row.get("courier_remark") or "").strip().casefold())
    if missing:
        body.pop(missing, None)
    return {"kind": "address", "body": body, "ask": missing or "correct"}


def extract_fields(text, ask):
    """Extract only explicit fields or an answer to the specific question just asked."""
    text = " ".join(text.split()).strip(" .।")
    fields = {}
    pins = list(_PIN.finditer(text))
    if len(pins) > 1 or re.search(r"\d{7,}|(?:\d[ -]?){10}|@|https?://", text, re.I):
        return {}
    if pins:
        pin = pins[0]
        if text[pin.end():].strip(" ,") not in ("", "hai", "है"):
            return {}
        fields["pincode"] = pin[1]
        text = _PIN_LABEL.sub("", text[:pin.start()]).strip(" ,.")
    # Preserve commas in the street. Strip the introduction before the first house number.
    text = re.sub(r"^.*?address is wrong\.\s*", "", text, flags=re.I)
    if re.search(r"\d", text):
        text = _LINE_PREFIX.sub("", text, count=1)
    street = []
    for part in text.split(","):
        part = part.strip()
        if not part:
            continue
        city = _CITY.fullmatch(part)
        marker = _LANDMARK.fullmatch(part) or _NEAR.fullmatch(part)
        if city:
            fields["city"] = city[1].strip()
        elif marker:
            fields["landmark"] = marker[1].strip()
        else:
            street.append(part)
    line = ", ".join(street)
    if re.search(r"\d", line) and any(c.isalpha() for c in line):
        fields["line1"] = line
    elif not fields and ask in ("landmark", "city") and line and len(line) <= 100:
        fields[ask] = line
    return fields


@dataclass(frozen=True)
class AddressStep:
    draft: dict = field(repr=False)
    language: str
    question: str | None = field(repr=False)
    state: str = "waiting"


def address_step(case, text, serviceable):
    """None means another flow owns this message. Only a confirmed draft can be written."""
    if not case.agent_can_reply:
        return None
    active = case.draft.get("kind") == "address"
    intent = interpret_reply(text)
    if not active and intent.kind != "address_update" and (
        case.reason_code != "ADDRESS_ISSUE" or case.draft.get("kind") == "reattempt"
    ):
        return None
    if intent.kind not in ("address_update", "clarify", "affirm", "deny", "language"):
        return None
    language = intent.language or case.language or "en"
    words = PROMPTS[language]
    body = dict(case.draft["body"]) if active else {}
    ask = case.draft.get("ask", "correct")
    changed = extract_fields(text, ask) if intent.kind in ("address_update", "clarify") else {}

    def prompt(key):
        needed = "pincode" if key in ("retry", "unsupported") else key
        return AddressStep({"kind": "address", "body": body, "ask": needed}, language, words[key])

    if intent.kind == "deny":
        return prompt("correct")
    confirming = active and case.state == "confirming"
    if confirming and intent.kind == "clarify" and not changed and repeat_proposal(text):
        # The existing private proposal is still valid. Recheck serviceability on yes.
        address = ", ".join(body[k] for k in FIELDS)
        return AddressStep(case.draft, language, words["confirm"].format(address=address), "confirming")
    if not changed and not (confirming and intent.kind in ("affirm", "language")):
        if re.fullmatch(r"[0-9]+", text.strip()) or _PIN_LABEL.search(text.strip()):
            body.pop("pincode", None)
            return prompt("pincode")
        return prompt("correct" if confirming else ask)

    body.update(changed)
    if "pincode" in body and not re.fullmatch(r"[0-9]{6}", body["pincode"]):
        del body["pincode"]
        return prompt("pincode")
    for key in FIELDS:
        if not body.get(key):
            return prompt(key)
    try:
        if not serviceable(body["pincode"]):
            del body["pincode"]
            return prompt("unsupported")
    except TMSError:
        return prompt("retry")

    draft = {"kind": "address", "body": body}
    if confirming and intent.kind == "affirm" and draft == case.draft:
        return AddressStep(draft, language, None, "confirming")
    address = ", ".join(body[k] for k in FIELDS)
    return AddressStep(draft, language, words["confirm"].format(address=address), "confirming")


def save_address_turn(chat, case, step, *, raw_text=None):
    """The serviceability call ran outside the lock. Discard stale results after a race."""
    with chat.db.transaction():
        current = chat.get(case.id, lock=True)
        if not current.agent_can_reply or current.proposal_version != case.proposal_version:
            return False
        turn = chat.record_reply(case.id, masked_text="[ADDRESS]", language=step.language, raw_text=raw_text)
        if not turn:
            return False
        if step.question is None:
            chat._event(case.id, "address_confirmation_received")
            return True
        chat.db.execute("""
            UPDATE ndr.conversations SET state=%s, draft=%s, proposal_version=proposal_version+1
            WHERE id=%s
        """, (step.state, Jsonb(step.draft), case.id))
        safe = "[ADDRESS CONFIRMATION]" if step.state == "confirming" else step.question
        if not chat.record_question(case.id, reply_to=turn, masked_text=safe):
            raise RuntimeError("Address question could not be saved.")
        chat._event(case.id, "address_proposed" if step.state == "confirming" else "address_details_requested")
        return True

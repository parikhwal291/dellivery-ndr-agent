"""Interpret one reply locally. A label is never permission to change a shipment."""

from dataclasses import dataclass
import re
import unicodedata


@dataclass(frozen=True)
class Intent:
    kind: str
    language: str | None = None
    day_offset: int | None = None  # Days from the reply date in India.
    slot: str | None = None


LANGUAGES = {
    "english": "en", "hindi": "hi", "हिंदी": "hi", "हिन्दी": "hi",
    "hinglish": "hinglish", "tamil": "ta", "தமிழ்": "ta",
}
# Match the entire answer. A positive word inside a correction is not consent.
YES = {
    "yes", "yes please", "yes please do", "yes correct", "correct", "ok", "okay", "confirm",
    "sure", "sure please", "sounds good", "go ahead", "yes go ahead", "please go ahead",
    "yes thats right", "thats fine", "that works", "that works for me", "yes thats fine",
    "haan", "han", "haa", "ha", "haan sahi hai", "haan ji", "ji haan", "ji han", "haan bilkul", "haan ji bilkul", "bilkul",
    "हाँ", "हां", "हा", "हाँ सही है", "हां सही है", "हाँ जी", "हां जी", "जी हाँ", "जी हां", "बिल्कुल",
    "ஆம்", "சரி", "ஆம் சரி", "ஆமாம்", "ஆமாம் சரி", "சரி தான்", "சரிதான்", "சரி செய்யுங்கள்",
    "जी हाँ सही है", "சரி சரி", "சரிங்க", "சரி ஓகே", "ஆமாம் அதுதான் சரி",
    "theek hai", "thik hai", "haan theek hai", "haan thik hai", "ji theek hai", "ji thik hai",
    "theek hai ji", "thik hai ji", "ठीक है", "ठीक है जी", "हाँ ठीक है", "हां ठीक है", "जी ठीक है",
}
_HINGLISH_CONSENT = re.compile(r"chalega(?: (?:ji )?kar (?:dijiye|do))?")
NO = {
    "no", "nope", "no thanks", "no thank you", "no please dont", "please dont", "not now",
    "nahi", "nahin", "nahi ji", "nahin ji", "ji nahi", "ji nahin", "abhi nahi", "bilkul nahi",
    "नहीं", "नही", "जी नहीं", "नहीं जी", "अभी नहीं", "बिल्कुल नहीं",
    "இல்லை", "வேண்டாம்", "இல்லை நன்றி", "வேண்டாம் நன்றி", "இப்போது வேண்டாம்",
}
_HINGLISH_DEFER = re.compile(r"(?:abhi )?rehne (?:do|dijiye)(?: abhi)?")
NEGATIONS = (
    "not", "dont", "didnt", "cant", "cannot", "never", "no", "wont", "mat", "nahi", "nahin",
    "मत", "नहीं", "नही", "வேண்டாம்", "முடியாது", "வேண்டியதில்லை", "இல்லை",
    "மாட்டேன்", "மாட்டோம்", "மாட்டார்", "மாட்டார்கள்", "மாட்டான்", "மாட்டாள்",
)
NOT_ORDERED = (
    "never ordered", "didnt order", "did not order", "not ordered", "order nahi kiya",
    "order hi nahi kiya", "ऑर्डर नहीं किया", "ஆர்டர் செய்யவில்லை",
)
REFUSALS = (
    *NOT_ORDERED, "return it", "return the parcel", "send it back", "cancel",
    "dont want it", "dont want the parcel",
    "do not want it", "do not want the parcel", "nahi chahiye", "nahin chahiye",
    "wapas le", "wapas bhej", "नहीं चाहिए", "वापस ले", "रद्द",
    "திருப்பி அனுப்புங்கள்", "ரத்து", "பார்சல் வேண்டாம்", "இனி வேண்டாம்",
)
# Match whole phrases separated by whitespace, including words with Indian vowel marks.
REFUSAL_PATTERN = re.compile(r"(?<!\S)(?:" + "|".join(map(re.escape, REFUSALS)) + r")(?!\S)")
# Match the object of the request. A bare reference to stopping a parcel,
# a driver or a delivery is not permission to block customer contact.
_CONTACT = r"(?:(?:delivery|order|whatsapp) )?(?:messages?|msgs?|texts?|sms|notifications?|updates?)"
_STOP_CONTACT_LIST = r"(?:(?:your|the|this) )?(?:contact|text|messaging|mailing|sms|whatsapp) list"
_EN_STOP = re.compile(
    r"(?:(?:can|could|would) you |i (?:want|would like) to |id like to )?"
    r"(?:(?:please|kindly|just) ){0,2}(?:"
    # A direct command about contacting me still applies with a complaint appended.
    r"stop (?:messaging|texting|contacting)(?: me(?: .*)?)?|"
    rf"stop (?:sending (?:me )?)?(?:(?:these|all|your) )?{_CONTACT}|"
    r"(?:dont|do not|never) (?:message|text|contact|msg) me(?: .*)?|"
    rf"(?:dont|do not|never) send (?:me )?(?:any )?(?:(?:more|further) )?{_CONTACT}|"
    rf"(?:no more |i (?:dont|do not) want (?:any )?(?:more )?){_CONTACT}|"
    rf"(?:remove|delete) my (?:phone |mobile )?number(?: from {_STOP_CONTACT_LIST})?|"
    rf"take (?:me|my (?:phone |mobile )?number) off {_STOP_CONTACT_LIST}|"
    rf"opt out(?: of (?:these )?{_CONTACT})?|unsubscribe(?: me)?)"
    r"(?: (?:ever again|again|anymore|any more|from now on|please|thanks|now|"
    r"on whatsapp|about (?:this|my|the) (?:order|delivery|parcel))){0,3}"
)
_HINGLISH_STOP = re.compile(
    rf"(?<!\S){_CONTACT} (?:"
    r"(?:mat|na) (?:karna|karo|kro|kijiye|bhejo|bhejna|bhejiye)|"
    r"(?:(?:bhejna|karna) )?bandh? (?:karo|kro|kar do|kar dijiye|kijiye)|"
    r"(?:nahi|nahin) chahiye)(?!\S)"
)
_HINGLISH_STOP_FIRST = re.compile(
    rf"(?:please )?bandh? (?:karo|kro|kar do|kar dijiye|kijiye) "
    rf"(?:(?:ye|yeh|ye wale|yeh wale) )?{_CONTACT}(?: please)?"
)
_HINGLISH_NO_FURTHER_SENDS = re.compile(
    r"(?:please )?(?:aage se|ab se) (?:mujhe )?kuch(?: bhi)? "
    r"(?:mat|na) (?:bhejo|bhejna|bhejiye)(?: please)?"
)
_HINDI_CONTACT = r"(?:मैसेज|मेसेज|संदेश|एसएमएस|मैसेजेस|नोटिफिकेशन)"
_HINDI_STOP = re.compile(
    rf"(?<!\S){_HINDI_CONTACT} (?:"
    r"(?:मत|न|ना) (?:करो|करना|करें|कीजिए|भेजो|भेजना|भेजें|भेजिए)|"
    r"(?:(?:करना|भेजना) )?बंद (?:करो|करें|कर दो|कर दीजिए|कीजिए)|नहीं चाहिए)(?!\S)"
)
_HINDI_NO_MORE = re.compile(
    rf"(?:(?:कृपया|अब|दोबारा|मुझे|मेरे (?:फोन )?नंबर पर|कोई|और) ){{0,6}}"
    rf"{_HINDI_CONTACT} नहीं (?:भेजना|भेजें|भेजिए|भेजो)(?: कृपया)?"
)
_TAMIL_CONTACT = r"(?:மெசேஜ்|மெசேஜ்கள்|மேசேஜ்|செய்தி|செய்திகள்|குறுஞ்செய்தி|குறுஞ்செய்திகள்|எஸ்எம்எஸ்)"
_TAMIL_STOP = re.compile(
    rf"(?<!\S){_TAMIL_CONTACT} "
    r"(?:அனுப்பாதீர்கள்|அனுப்பாதீங்க|அனுப்பாதே|பண்ணாதீங்க|(?:(?:அனுப்ப|பண்ண) )?வேண்டாம்|"
    r"(?:அனுப்புவதை )?நிறுத்துங்கள்)(?!\S)"
)
_TAMIL_DO_NOT_MESSAGE = re.compile(
    rf"(?:(?:தயவுசெய்து|எனக்கு|இனி|என் எண்ணுக்கு|எனது எண்ணுக்கு) ){{0,3}}{_TAMIL_CONTACT} "
    r"(?:செய்யாதீர்கள்|செய்யாதீங்க|செய்யாதே|அனுப்பக்கூடாது|அனுப்பக் கூடாது)"
)
_TAMIL_NO_FURTHER_SENDS = re.compile(
    r"(?:தயவுசெய்து )?(?:இனி|இனிமேல்) (?:எனக்கு )?எதுவும் "
    r"(?:அனுப்ப வேண்டாம்|அனுப்பாதீர்கள்|அனுப்பாதீங்க)"
)
DAYS = {
    0: ("today", "aaj", "आज", "இன்று", "இன்றே"),
    1: ("tomorrow", "kal", "कल", "நாளை"),
    2: ("day after tomorrow", "parso", "parson", "परसों", "परसो", "நாளை மறுநாள்"),
}
# Python's date.weekday() counts from Monday (0) through Sunday (6).
WEEKDAYS = {
    name: index
    for index, names in enumerate((
        "monday mon somvar somvaar somwar somwaar सोमवार திங்கள் திங்கட்கிழமை",
        "tuesday tue tues mangalvar mangalvaar mangalwar मंगलवार செவ்வாய் செவ்வாய்க்கிழமை",
        "wednesday wed budhvar budhvaar budhwar बुधवार புதன் புதன்கிழமை",
        "thursday thu thur thurs guruvar guruvaar guruwar गुरुवार बृहस्पतिवार வியாழன் வியாழக்கிழமை",
        "friday fri shukravar shukravaar shukrawar शुक्रवार வெள்ளி வெள்ளிக்கிழமை",
        "saturday sat shanivar shanivaar shaniwar शनिवार சனி சனிக்கிழமை",
        "sunday sun ravivar ravivaar raviwar रविवार ஞாயிறு ஞாயிற்றுக்கிழமை",
    ))
    for name in names.split()
}

SLOTS = {
    "morning": ("morning", "subah", "subha", "सुबह", "காலை"),
    "afternoon": ("afternoon", "dopahar", "dopaher", "dophar", "दोपहर", "மதியம்"),
    "evening": ("evening", "shaam", "sham", "शाम", "மாலை", "சாயங்காலம்"),
}


def _clean(text: str) -> str:
    # Keep vowel marks in Indian scripts. Python's \w would drop some of them.
    text = unicodedata.normalize("NFKC", text).casefold().replace("’", "'")
    text = re.sub(r"(?<=\w)'(?=\w)", "", text)
    return " ".join(re.sub(r"[.,!?;:।|/()\"'\-…]+", " ", text).split())


def _has(text: str, *phrases: str) -> bool:
    padded = f" {text} "
    return any(f" {phrase} " in padded for phrase in phrases)


def return_reason(text: str) -> str:
    """Only a fixed reason, never the customer's raw message, goes to the courier."""
    if _has(_clean(text), *NOT_ORDERED):
        return "Customer did not order"
    return "Customer declined delivery"


def _language(text: str) -> str | None:
    # A short neutral reply like OK should keep the current conversation language.
    if re.search("[அ-௿]", text):
        return "ta"
    if re.search("[ऀ-ॿ]", text):
        return "hi"
    if _has(text, "haan", "han", "kal", "aaj", "parso", "parson", "shaam", "sham",
            "subah", "subha", "dopahar", "dophar", "hai", "kya", "karo", "nahi",
            "nahin", "chahiye", "bhej", "bhejo", "do toh", "lunga", "kaun", "batao", "ho", "ghar ka",
            "theek hai", "thik hai", "bilkul"):
        return "hinglish"
    if _has(text, "i", "you", "it", "please", "the", "my", "me", "tomorrow", "today",
            "morning", "afternoon", "evening", "deliver", "return", "want", "send", "is"):
        return "en"
    return None


def _days(words: str) -> tuple[set[int], bool]:
    """Return known days and flag any unparsed date clues separately."""
    # Count "day after tomorrow" as one choice, even though it contains "tomorrow".
    remaining = f" {words} "
    days = set()
    for offset in (2, 1, 0):
        for phrase in DAYS[offset]:
            if f" {phrase} " in remaining:
                days.add(offset)
                remaining = remaining.replace(f" {phrase} ", " ")
    # Check only what is left, so the "day" in "day after tomorrow" is already gone.
    unknown_date = any(char.isdigit() for char in remaining) or _has(
        remaining, *WEEKDAYS, "day", "days", "week", "weeks",
        "weekend", "month", "months", "yesterday", "din", "hafte", "दिन", "हफ्ते", "நாள்", "நாட்கள்",
    )
    return days, unknown_date


def repeat_proposal(text: str) -> bool:
    """Only for unclear replies. Re-ask unless a refusal or correction disarms consent."""
    words = _clean(text)
    # Negative grammar can describe uncertainty about the question itself.
    if words in {"not sure", "i am not sure", "im not sure", "i dont understand",
                 "samajh nahi aaya", "समझ नहीं आया", "समझ नहीं आया जी", "புரியவில்லை"}:
        return True
    days, unknown = _days(words)
    if days or unknown or any(_has(words, *phrases) for phrases in SLOTS.values()):
        return False
    return not _has(words, *NEGATIONS, *NO, "wait", "wrong", "instead", "change", "hold on",
                    "rukna", "ruko", "galat", "badlo", "रुकिए", "गलत", "बदलो", "बदलें",
                    "தவறு", "மாற்றவும்", "காத்திருங்கள்")


def _opt_out(text: str, words: str) -> Intent | None:
    if words in {"stop", "stop please", "please stop", "stop stop", "unsubscribe"}:
        return Intent("opt_out")
    # Keep negation local to each instruction, e.g. "don't stop delivery,
    # just stop texting me". Test English commands from the start of the
    # clause so "don't stop texting" and "how do I opt out?" cannot match.
    for part in re.split(r"[,;.!?।\n]+|\s+(?:and|but|lekin|लेकिन|ஆனால்)\s+", text, flags=re.I):
        clause = _clean(part)
        if _EN_STOP.fullmatch(clause):
            return Intent("opt_out", "en")
        # For an unspecified object, require an explicit request about future sends.
        if (_HINGLISH_STOP.search(clause) or _HINGLISH_STOP_FIRST.fullmatch(clause)
                or _HINGLISH_NO_FURTHER_SENDS.fullmatch(clause)
                or clause in {"stop bhejna", "stop bhejna band karo"}):
            return Intent("opt_out", "hinglish")
        if _HINDI_STOP.search(clause) or _HINDI_NO_MORE.fullmatch(clause):
            return Intent("opt_out", "hi")
        if (_TAMIL_STOP.search(clause) or _TAMIL_DO_NOT_MESSAGE.fullmatch(clause)
                or _TAMIL_NO_FURTHER_SENDS.fullmatch(clause)):
            return Intent("opt_out", "ta")
    return None


def interpret_reply(text: str, *, awaiting_pincode: bool = False) -> Intent:
    """Classify a message without saving its text, contacting a model or calling the TMS."""
    words = _clean(text)
    if words in LANGUAGES:
        return Intent("language", LANGUAGES[words])
    language = _language(words)

    def has(*phrases: str) -> bool:
        return _has(words, *phrases)

    stop = _opt_out(text, words)
    if stop:
        return stop
    if has("idiot", "idiots", "go to hell", "stop wasting my time", "useless", "pagal",
           "bekaar", "बेकार", "बेवकूफ", "பயனற்றவர்கள்", "முட்டாள்"):
        return Intent("close_politely", language)
    # In a missed call, छूट is a verb. Preserve any separate discount request.
    offer_words = re.sub(r"(?<!\S)(?:कॉल|काल|फोन|फ़ोन) छूट (?:गई|गयी|गया|गए)(?!\S)", " ", words)
    if _has(offer_words, "refund", "discount", "free delivery", "free shipping", "छूट", "रिफंड",
           "मुफ्त डिलीवरी", "தள்ளுபடி", "இலவச டெலிவரி", "பணத்தை திருப்பி"):
        return Intent("no_promise", language)
    if has("already paid", "already prepaid", "i paid", "ive paid", "i have paid", "paid already", "payment done",
           "pay kar diya", "payment ho gayi", "भुगतान कर दिया", "पैसे दे दिए",
           "பணம் செலுத்திவிட்டேன்", "ஏற்கனவே செலுத்தி"):
        return Intent("payment_claim", language)
    if has("human", "speak to someone", "talk to an agent", "customer care",
           "agent se", "insaan se", "इंसान से", "एजेंट से", "மனிதரிடம்", "ஊழியரிடம்"):
        return Intent("handoff", language)
    if has("cricket", "score", "match kaun", "phone batao", "recommend", "weather",
           "मैच", "मौसम", "மேட்ச்", "வானிலை"):
        return Intent("redirect", language)

    # A yes/no is a reply to the last question. Only the caller knows what was asked.
    hesitant = re.search(r"\?|\.{2,}", unicodedata.normalize("NFKC", text))
    if _HINGLISH_CONSENT.fullmatch(words) and not hesitant:
        return Intent("affirm", "hinglish")
    if _HINGLISH_DEFER.fullmatch(words):
        return Intent("deny", "hinglish")
    if words in YES and not hesitant:
        return Intent("affirm", language)
    if words in NO and not hesitant:
        return Intent("deny", language)
    # A customer who still wants the parcel needs a date and slot before any booking.
    if words in {"i still want it", "i want the parcel", "i want it", "yes i want it", "deliver it",
                 "haan chahiye", "mujhe chahiye", "हाँ चाहिए", "मुझे चाहिए",
                 "ஆம் வேண்டும்", "பார்சல் வேண்டும்"}:
        return Intent("reattempt", language)

    # "didnt order" is itself a refusal. In "didnt cancel", "didnt" is left over.
    remaining, matches = REFUSAL_PATTERN.subn(" ", words)
    refusal = matches > 0
    if refusal and _has(remaining, *NEGATIONS):
        return Intent("clarify", language)
    address = has("address", "pincode", "pin code", "landmark", "house number", "flat number",
                  "ghar ka number", "pata galat", "पता", "पिनकोड", "पिन कोड", "मकान",
                  "முகவரி", "பின்கோடு", "அஞ்சல் குறியீடு", "அடையாளம்")
    if awaiting_pincode and re.search(r"(?<!\d)[0-9]{5,6}(?!\d)", words):
        address = True
    prepaid = has("prepaid", "pay online", "online pay", "online payment", "upi link",
                  "payment link", "ऑनलाइन", "यूपीआई", "ஆன்லைனில்", "ஆன்லைன்", "யுபிஐ")

    days, unknown_date = _days(words)
    slots = {slot for slot, phrases in SLOTS.items() if has(*phrases)}
    schedule = bool(days or slots) or has("reschedule", "reattempt", "try again", "deliver again",
                                        "dobara", "दोबारा", "மீண்டும்")
    if sum((refusal, address, prepaid, schedule)) != 1:
        return Intent("clarify", language)
    if refusal:
        return Intent("rto", language)
    if address:
        return Intent("address_update", language)
    # A past problem can explain a new request without negating it.
    request = words
    for past_problem in ("did not have cash", "nahi tha", "नहीं था", "பணம் இல்லை"):
        request = request.replace(past_problem, "")
    if _has(request, *NEGATIONS):
        return Intent("clarify", language)
    if prepaid:
        return Intent("prepaid", language)
    if unknown_date or len(days) > 1 or len(slots) > 1:
        return Intent("clarify", language)
    return Intent("reattempt", language, next(iter(days), None), next(iter(slots), None))

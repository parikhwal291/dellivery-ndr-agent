"""Draft the first chat message locally from a delivery failure report."""

from datetime import datetime, timedelta

from brand_policy import DEFAULT, policy_for
from tms_client import IST


GREETINGS = {
    "en": "Hi, this is Dellivery.",
    "hi": "नमस्ते, हम Dellivery से हैं।",
    "hinglish": "Namaste, hum Dellivery se hain.",
    "ta": "வணக்கம், இது Dellivery.",
}
FORMAL_GREETINGS = {
    "en": "Good day. This is the Dellivery service desk.",
    "hi": "नमस्कार। यह Dellivery सहायता केंद्र है।",
    "hinglish": "Namaskar. Yeh Dellivery ka sahayata kendra hai.",
    "ta": "வணக்கம். இது Dellivery சேவை மையம்.",
}
COD_RESCHEDULE = {
    "en": "Online payment is unavailable for this parcel. Please choose another delivery date and time.",
    "hi": "इस पार्सल के लिए ऑनलाइन भुगतान उपलब्ध नहीं है। कृपया डिलीवरी की दूसरी तारीख और समय चुनें।",
    "hinglish": "Is parcel ke liye online payment nahi hai. Kripya delivery ki doosri date aur time chunein.",
    "ta": "இந்தப் பார்சலுக்கு ஆன்லைன் கட்டணம் கிடைக்காது. டெலிவரிக்கு வேறு தேதியையும் நேரத்தையும் தேர்ந்தெடுக்கவும்.",
}

QUESTIONS = {
    "CUSTOMER_NOT_REACHABLE": {
        "en": "We couldn't reach you when we tried to deliver your parcel. Would you still like to receive it?",
        "hi": "पार्सल पहुँचाते समय आपसे संपर्क नहीं हो पाया। क्या आप अब भी पार्सल लेना चाहेंगे?",
        "hinglish": "Delivery ke waqt aapse baat nahi ho paayi. Kya aap ab bhi parcel lena chahenge?",
        "ta": "பார்சல் கொடுக்க வந்தபோது உங்களைத் தொடர்புகொள்ள முடியவில்லை. உங்களுக்கு இன்னும் பார்சல் வேண்டுமா?",
    },
    "FUTURE_DELIVERY_REQUESTED": {
        "en": "When should we try again? Choose a date ({dates}) and a time of day (morning, afternoon or evening).",
        "hi": "हम दोबारा कब आएँ? एक तारीख ({dates}) और समय (सुबह, दोपहर या शाम) चुनें।",
        "hinglish": "Hum dobara kab aayein? Ek date ({dates}) aur time (subah, dopahar ya shaam) chunein.",
        "ta": "மீண்டும் எப்போது வரலாம்? ஒரு தேதியையும் ({dates}) நேரத்தையும் (காலை, மதியம் அல்லது மாலை) தேர்வு செய்யுங்கள்.",
    },
    "COD_NOT_READY": {
        "en": "Would you like to pay online or choose another delivery time?",
        "hi": "आप ऑनलाइन भुगतान करना चाहेंगे या डिलीवरी के लिए कोई और समय चुनेंगे?",
        "hinglish": "Aap online payment karna chahenge ya delivery ke liye doosra time chunenge?",
        "ta": "ஆன்லைனில் பணம் செலுத்த விரும்புகிறீர்களா அல்லது வேறு நேரத்தில் பார்சலைப் பெற விரும்புகிறீர்களா?",
    },
    "CUSTOMER_REFUSED": {
        "en": "Would you like us to return the parcel to the sender, or would you still like to receive it?",
        "hi": "क्या हम पार्सल भेजने वाले को वापस कर दें या आप इसे लेना चाहेंगे?",
        "hinglish": "Kya hum parcel sender ko wapas bhej dein ya aap ise lena chahenge?",
        "ta": "பார்சலை அனுப்பியவருக்குத் திருப்பி அனுப்பலாமா அல்லது நீங்கள் பெற்றுக்கொள்ள விரும்புகிறீர்களா?",
    },
    "ADDRESS_ISSUE": {
        "en": "We had trouble finding your address. Which part should we correct?",
        "hi": "हमें आपका पता ढूँढने में दिक्कत हुई। पते में क्या सुधार करना है?",
        "hinglish": "Humein aapka address dhoondhne mein dikkat hui. Address mein kya theek karna hai?",
        "ta": "உங்கள் முகவரியைக் கண்டுபிடிக்க முடியவில்லை. முகவரியில் எதைத் திருத்த வேண்டும்?",
    },
}

# Only recognised remarks select a question. Never quote free-form courier notes.
ADDRESS_QUESTIONS = {
    "address incomplete, house number missing": {
        "en": "Could you share the house or flat number and street for this delivery?",
        "hi": "क्या आप डिलीवरी के लिए मकान या फ्लैट नंबर और गली का नाम बता सकते हैं?",
        "hinglish": "Delivery ke liye house ya flat number aur street ka naam bata sakte hain?",
        "ta": "பார்சலை வழங்க உங்கள் வீட்டு எண் அல்லது ஃபிளாட் எண்ணையும் தெருப் பெயரையும் சொல்ல முடியுமா?",
    },
    "could not locate, landmark needed": {
        "en": "What nearby landmark would help our courier find your address?",
        "hi": "आपके पते के पास कौन-सी दुकान या खास जगह है जिससे पता ढूँढने में मदद मिलेगी?",
        "hinglish": "Aapke address ke paas koi landmark hai, jaise koi dukaan ya school?",
        "ta": "உங்கள் வீட்டைக் கண்டுபிடிக்க அருகிலுள்ள கடை அல்லது வேறு அடையாளத்தைச் சொல்ல முடியுமா?",
    },
    "pincode mismatch": {
        "en": "The PIN code didn't match the delivery area. What's the correct six-digit PIN code?",
        "hi": "पिन कोड डिलीवरी वाले इलाके से मेल नहीं खाया। सही छह अंकों का पिन कोड क्या है?",
        "hinglish": "PIN code delivery area se match nahi hua. Sahi 6-digit PIN code kya hai?",
        "ta": "அஞ்சல் குறியீடு உங்கள் பகுதிக்குப் பொருந்தவில்லை. சரியான ஆறு இலக்க அஞ்சல் குறியீடு என்ன?",
    },
}


def delivery_window(today):
    return [today + timedelta(days=offset) for offset in range(4)]


def delivery_dates(today):
    """The opening and subsequent questions must offer the same dates."""
    return [day for day in delivery_window(today) if day.weekday() != 6]


def opening_greeting(language, brand):
    return (FORMAL_GREETINGS if policy_for(brand).formal else GREETINGS)[language]


def opening_message(reason_code: str, preferred_language: str | None, courier_remark: str | None = None,
                    *, brand: str = "") -> str | None:
    """Return a draft. An unknown failure reason needs desk review."""
    questions = QUESTIONS.get(reason_code)
    if questions is None:
        return None
    if reason_code == "ADDRESS_ISSUE":
        remark = (courier_remark or "").strip().casefold()
        questions = ADDRESS_QUESTIONS.get(remark, questions)

    preference = (preferred_language or "").strip().lower()
    policy = policy_for(brand)
    language = policy.language(preference)
    question = questions[language]
    if reason_code == "COD_NOT_READY" and not policy.allows("payment-mode"):
        question = COD_RESCHEDULE[language]
    if reason_code == "FUTURE_DELIVERY_REQUESTED":
        today = datetime.now(IST).date()
        dates = ", ".join(day.strftime("%d/%m") for day in delivery_dates(today))
        question = question.format(dates=dates)

    text = f"{opening_greeting(language, brand)} {question}"
    if preference not in policy.languages:
        text += (f"\nReply in {policy.language_choices}." if policy.languages != DEFAULT.languages
                 else "\nReply in English, हिंदी, Hinglish or தமிழ்.")
    return text

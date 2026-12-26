"""Local policy replies take precedence over proposals and shipment writes."""
from brand_policy import policy_for
from openings import opening_greeting, opening_message


TEXT = {
    "brand_language": {
        "en": "Please choose one of these languages for this delivery: {languages}.",
        "hi": "इस डिलीवरी के लिए इनमें से किसी भाषा में जवाब दें: {languages}।",
        "hinglish": "Is delivery ke liye inmein se ek language mein reply karein: {languages}.",
        "ta": "இந்த டெலிவரிக்கு இவற்றில் ஒரு மொழியில் பதிலளிக்கவும்: {languages}.",
    },
    "handoff": {
        "en": "I've passed this to the delivery desk. A person can help you here.",
        "hi": "मैंने यह मामला डिलीवरी टीम को भेज दिया है। टीम का कोई सदस्य यहाँ आपकी मदद कर सकता है।",
        "hinglish": "Maine aapki request delivery team ko bhej di hai. Team ka koi member yahan help kar sakta hai.",
        "ta": "உங்கள் கோரிக்கையை டெலிவரி குழுவுக்கு அனுப்பியுள்ளேன். குழுவினர் இங்கே உதவலாம்.",
    },
    "close_politely": {
        "en": "I'm sorry this has been frustrating. I'll close the chat here. The delivery desk can help if needed.",
        "hi": "परेशानी के लिए खेद है। मैं यह चैट बंद कर रहा हूँ। ज़रूरत हो तो डिलीवरी टीम मदद कर सकती है।",
        "hinglish": "Pareshani ke liye maaf kijiye. Main yeh chat band kar raha hoon. Zaroorat ho toh delivery team help kar sakti hai.",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இந்த உரையாடலை இங்கே முடிக்கிறேன். தேவைப்பட்டால் டெலிவரி குழு உதவலாம்.",
    },
    "no_promise": {
        "en": "I can't offer refunds, discounts or free delivery.",
        "hi": "मैं रिफंड, छूट या मुफ्त डिलीवरी नहीं दे सकता।",
        "hinglish": "Main refund, discount ya free delivery offer nahi kar sakta.",
        "ta": "பணத்தைத் திருப்பித் தரவோ தள்ளுபடி அல்லது இலவச டெலிவரி வழங்கவோ என்னால் முடியாது.",
    },
    "redirect": {
        "en": "I can help with this parcel's delivery.",
        "hi": "मैं इस पार्सल की डिलीवरी में मदद कर सकता हूँ।",
        "hinglish": "Main is parcel ki delivery mein help kar sakta hoon.",
        "ta": "இந்தப் பார்சலின் டெலிவரி தொடர்பாக நான் உதவ முடியும்.",
    },
}


QUESTIONS = {
    "LATER": {
        "en": "Which date and later delivery slot would work for you?",
        "hi": "किस तारीख को और किस बाद के समय पर डिलीवरी चाहिए?",
        "hinglish": "Kaunsi date aur kaunsa later delivery slot theek rahega?",
        "ta": "எந்தத் தேதியில், எவ்வளவு நேரம் கழித்து வரலாம்?",
    },
    "AFTER_LUNCH": {
        "en": "Which date works for you, and would you prefer afternoon or evening?",
        "hi": "किस तारीख को डिलीवरी चाहिए और दोपहर या शाम में कौन सा समय ठीक रहेगा?",
        "hinglish": "Kaunsi date theek rahegi, aur dopahar ya shaam?",
        "ta": "எந்தத் தேதி வசதியாக இருக்கும்? மதியமா, மாலையா?",
    },
    "DATE": {
        "en": "Which exact delivery date do you mean? Please give the day and month.",
        "hi": "डिलीवरी के लिए कौन सी तारीख चाहिए? दिन और महीना बताइए।",
        "hinglish": "Delivery ki exact date kya hai? Din aur mahina batayein.",
        "ta": "எந்தத் தேதியில் டெலிவரி வேண்டும்? தேதியும் மாதமும் சொல்லுங்கள்.",
    },
    "OTHER_DAY": {
        "en": "Which other date and time would suit you?",
        "hi": "कौन सी दूसरी तारीख और समय आपके लिए ठीक रहेगा?",
        "hinglish": "Kaunsi doosri date aur time theek rahega?",
        "ta": "வேறு எந்தத் தேதியும் நேரமும் உங்களுக்கு வசதியாக இருக்கும்?",
    },
}


def safety_kind(case, intent, text):
    if intent.kind in TEXT:
        return intent.kind
    # A proposal owns its clarification. Generic safety replies clear the draft.
    if case.state == "confirming" and case.draft.get("kind") in ("reattempt", "address", "payment-mode", "rto"):
        return None
    # Dates and free-form address answers have their own local parsers.
    if (intent.kind == "clarify" and case.reason_code != "ADDRESS_ISSUE"
            and case.draft.get("kind") != "address" and not any(c.isdigit() for c in text)):
        return "clarification"
    return None


def safety_reply(chat, case, language, kind, *, label=None, raw_text=None):
    """Withdraw stale consent, log a safe label, and stop automation on close or handoff."""
    with chat.db.transaction():
        current = chat.get(case.id, lock=True)
        if not current.agent_can_reply or current.proposal_version != case.proposal_version:
            return None
        if kind == "clarification":
            previous = chat.db.execute("""
                SELECT event_code FROM ndr.timeline_events
                WHERE conversation_id=%s ORDER BY id DESC LIMIT 1
            """, (case.id,)).fetchone()
            if previous == ("clarification",):
                kind = "handoff"

        language = language or current.language or "en"
        answer = TEXT.get(kind, {}).get(language, "")
        state = {"handoff": "handoff", "close_politely": "closed"}.get(kind, "waiting")
        if kind == "brand_language":
            answer = answer.format(languages=policy_for(current.brand).language_choices)
        elif kind == "clarification" and label in QUESTIONS:
            answer = QUESTIONS[label][language]
        elif state == "waiting":
            prompt = opening_message(current.reason_code, language, brand=current.brand).removeprefix(
                opening_greeting(language, current.brand))
            answer = (answer + prompt).strip()
        turn = chat.record_reply(case.id, masked_text="[CUSTOMER REQUEST]", language=language, raw_text=raw_text)
        if not turn or not chat.record_question(case.id, reply_to=turn, masked_text=answer):
            return None
        chat.db.execute("""
            UPDATE ndr.conversations SET state=%s, draft='{}', proposal_version=proposal_version+1
            WHERE id=%s
        """, (state, case.id))
        chat._event(case.id, kind)
        return answer

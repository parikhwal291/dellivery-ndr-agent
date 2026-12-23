"""Send confirmed shipment changes and report only verified outcomes."""
from datetime import date

from payment_returns import REJECTED as CHOICE_REJECTED, SUCCESS as CHOICE_SUCCESS
from reattempts import BookingConflict, WRITERS
from scheduling import SLOT_LABELS

ADDRESS_UPDATED = {
    "en": "Your delivery address has been updated.",
    "hi": "आपका डिलीवरी पता बदल दिया गया है।",
    "hinglish": "Aapka delivery address update ho gaya hai.",
    "ta": "உங்கள் டெலிவரி முகவரி புதுப்பிக்கப்பட்டது.",
}
ADDRESS_REJECTED = {
    "en": "We couldn't update the address. Please check the details and try again.",
    "hi": "पता नहीं बदला जा सका। कृपया जानकारी जाँच कर फिर भेजें।",
    "hinglish": "Address update nahi hua. Details check karke phir bhejiye.",
    "ta": "முகவரியை மாற்ற முடியவில்லை. விவரங்களைச் சரிபார்த்து மீண்டும் அனுப்புங்கள்.",
}
SCHEDULED = {
    "en": "Delivery is scheduled for {day} in the {slot}.",
    "hi": "आपकी डिलीवरी {day} को {slot} में तय हो गई है।",
    "hinglish": "Aapki delivery {day} ko {slot} mein schedule ho gayi hai.",
    "ta": "{day} அன்று {slot} டெலிவரி உறுதி செய்யப்பட்டுள்ளது.",
}
CHECKING = {
    "en": "We're checking whether your delivery change went through. It isn't confirmed yet.",
    "hi": "हम आपके बदलाव की जाँच कर रहे हैं। अभी डिलीवरी की पुष्टि नहीं हुई है।",
    "hinglish": "Hum delivery ka badlav check kar rahe hain. Abhi confirmation nahi mili hai.",
    "ta": "டெலிவரி மாற்றத்தைச் சரிபார்க்கிறோம். இன்னும் உறுதி செய்யப்படவில்லை.",
}
REJECTED = {
    "en": "We couldn't book that slot. Which other date and time would you prefer?",
    "hi": "वह समय तय नहीं हो सका। कोई दूसरी तारीख और समय बताइए।",
    "hinglish": "Woh slot book nahi hua. Koi aur date aur time bata sakte hain?",
    "ta": "அந்த நேரத்தைப் பதிவு செய்ய முடியவில்லை. வேறு தேதி மற்றும் நேரம் சொல்ல முடியுமா?",
}


def booking_result(chat, client, case, *, confirmed_version=None, reconnect=False):
    """A new booking requires a specific version. Pending cases reuse the existing write key."""
    kind = case.draft.get("kind")
    if kind not in WRITERS:
        return None
    booking = WRITERS[kind](chat.db, client)
    version = case.proposal_version if confirmed_version is None else confirmed_version
    if confirmed_version is None:
        if case.state != "pending" or case.blocked or case.operator_id:
            return None
        saved = chat.db.execute("""
            SELECT idempotency_key FROM ndr.actions
            WHERE account_ref=%s AND conversation_id=%s AND proposal_version=%s AND kind=%s
        """, (chat.account, case.id, version, booking.kind)).fetchone()
        if not saved:
            return None
        # A new customer message (possibly a correction) must never trigger another POST.
        booking.resume(saved[0], verify_only=not reconnect)
    else:
        try:
            booking.confirm(case.id, confirmed_version)
        except BookingConflict:
            # A correction, takeover or STOP can supersede this turn before the write.
            return None

    # STOP or a takeover may have arrived while the TMS was responding.
    with chat.db.transaction():
        current = chat.get(case.id, lock=True)
        if current.blocked or current.operator_id or current.proposal_version != version:
            return None
        status, body = chat.db.execute("""
            SELECT status, request_body FROM ndr.actions
            WHERE account_ref=%s AND conversation_id=%s AND proposal_version=%s AND kind=%s
        """, (chat.account, case.id, version, booking.kind)).fetchone()
        language = current.language or "en"
        if current.state == "resolved" and status == "succeeded":
            if kind == "reattempt":
                slots = dict(zip(("morning", "afternoon", "evening"), SLOT_LABELS[language]))
                text = SCHEDULED[language].format(day=date.fromisoformat(body["date"]).strftime("%d/%m/%Y"),
                                                  slot=slots[body["slot"]])
            elif kind == "address":
                text = ADDRESS_UPDATED[language]
            else:
                text = CHOICE_SUCCESS[kind][language]
        elif current.state == "waiting" and status == "rejected":
            text = {"address": ADDRESS_REJECTED, "reattempt": REJECTED}.get(kind, CHOICE_REJECTED)[language]
        elif current.state == "pending" and status in ("pending", "unverified"):
            text = CHECKING[language]
        else:
            return None

        latest = chat.db.execute("""
            SELECT sender, masked_text FROM ndr.messages WHERE conversation_id=%s ORDER BY id DESC LIMIT 1
        """, (case.id,)).fetchone()
        if latest == ("agent", text):
            return text if reconnect else None
        chat.db.execute("""
            INSERT INTO ndr.messages (conversation_id, sender, masked_text) VALUES (%s, 'agent', %s)
        """, (case.id, text))
        chat._event(case.id, "booking_status_sent" if kind == "reattempt" else kind + "_status_sent")
        return text

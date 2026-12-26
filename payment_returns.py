"""Rule-based payment and return proposals. Never collect payment credentials."""
from dataclasses import dataclass

from psycopg.types.json import Jsonb

from brand_policy import policy_for
from intents import repeat_proposal, return_reason
from openings import COD_RESCHEDULE, QUESTIONS


CONFIRM = {
    "payment-mode": {
        "en": "Switch from cash on delivery to online payment? Dellivery will send the payment link.",
        "hi": "क्या कैश की जगह ऑनलाइन भुगतान चुनें? Dellivery भुगतान का लिंक भेजेगा।",
        "hinglish": "Cash ki jagah online payment karna hai? Dellivery payment link bhejega.",
        "ta": "பணமாகச் செலுத்துவதற்குப் பதிலாக ஆன்லைனில் செலுத்த விரும்புகிறீர்களா? Dellivery பணம் செலுத்தும் இணைப்பை அனுப்பும்.",
    },
    "rto": {
        "en": "Should we return this parcel to the sender?",
        "hi": "क्या हम यह पार्सल भेजने वाले को वापस कर दें?",
        "hinglish": "Kya hum yeh parcel sender ko wapas bhej dein?",
        "ta": "இந்தப் பார்சலை அனுப்பியவருக்குத் திருப்பி அனுப்பலாமா?",
    },
}
SUCCESS = {
    "payment-mode": {
        "en": "Online payment is enabled. Please use the payment link from Dellivery.",
        "hi": "ऑनलाइन भुगतान चालू हो गया है। कृपया Dellivery के भुगतान लिंक का उपयोग करें।",
        "hinglish": "Online payment enable ho gaya hai. Dellivery ka payment link use karein.",
        "ta": "ஆன்லைன் கட்டணம் தேர்வு செய்யப்பட்டுள்ளது. Dellivery அனுப்பும் இணைப்பைப் பயன்படுத்துங்கள்.",
    },
    "rto": {
        "en": "The return to the sender is confirmed. Thank you for letting us know.",
        "hi": "पार्सल वापस भेजने की पुष्टि हो गई है। हमें बताने के लिए धन्यवाद।",
        "hinglish": "Parcel wapas bhejne ki confirmation mil gayi hai. Batane ke liye dhanyavaad.",
        "ta": "பார்சலைத் திருப்பி அனுப்புவது உறுதி செய்யப்பட்டது. தகவலுக்கு நன்றி.",
    },
}
REJECTED = {
    "en": "We couldn't make that change. What would you like to do next?",
    "hi": "बदलाव नहीं हो सका। अब आप क्या करना चाहेंगे?",
    "hinglish": "Badlav nahi ho paaya. Ab aap kya karna chahenge?",
    "ta": "மாற்றம் செய்ய முடியவில்லை. அடுத்து என்ன செய்ய விரும்புகிறீர்கள்?",
}
PAYMENT_REVIEW = {
    "en": "The delivery desk will check your payment. Please don't pay again or share payment details here.",
    "hi": "डिलीवरी टीम भुगतान की जाँच करेगी। दोबारा भुगतान न करें और यहाँ भुगतान की जानकारी न भेजें।",
    "hinglish": "Delivery team payment check karegi. Dobara pay mat kijiye aur payment details yahan mat bhejiye.",
    "ta": "டெலிவரி குழு உங்கள் கட்டணத்தைச் சரிபார்க்கும். மீண்டும் பணம் செலுத்தவோ கட்டண விவரங்களை இங்கு பகிரவோ வேண்டாம்.",
}
CANCELLED = {
    "en": "I haven't made that change. What would you like to do instead?",
    "hi": "मैंने बदलाव नहीं किया है। अब आप क्या करना चाहेंगे?",
    "hinglish": "Maine badlav nahi kiya hai. Ab aap kya karna chahenge?",
    "ta": "மாற்றம் செய்யப்படவில்லை. அடுத்து என்ன செய்ய விரும்புகிறீர்கள்?",
}


@dataclass(frozen=True)
class Choice:
    language: str
    draft: dict
    state: str
    question: str | None


def choice_step(case, text, intent):
    """Only a clear yes to an existing proposal authorises the exact saved action."""
    if not case.agent_can_reply:
        return None
    policy = policy_for(case.brand)
    language = policy.language(intent.language or case.language)
    if intent.kind == "payment_claim":
        return Choice(language, {}, "handoff", PAYMENT_REVIEW[language])
    online_choice = case.reason_code == "COD_NOT_READY" and text.strip().casefold() in {
        "online", "online please", "ऑनलाइन", "ஆன்லைன்",
    }
    active = case.draft.get("kind")
    prepaid_allowed = policy.allows("payment-mode")
    if not prepaid_allowed and (intent.kind == "prepaid" or online_choice):
        return Choice(language, {}, "waiting", COD_RESCHEDULE[language])
    if intent.kind in ("prepaid", "rto") or online_choice:
        if intent.kind == "prepaid" or online_choice:
            draft = {"kind": "payment-mode", "body": {"mode": "prepaid"}}
        else:
            draft = {"kind": "rto", "body": {"reason": return_reason(text)}}
        return Choice(language, draft, "confirming", CONFIRM[draft["kind"]][language])

    if active in CONFIRM and case.state == "confirming":
        if active == "payment-mode" and not prepaid_allowed:
            return Choice(language, {}, "waiting", COD_RESCHEDULE[language])
        if intent.kind == "affirm":
            return Choice(language, case.draft, "confirming", None)
        if intent.kind == "language" or (intent.kind == "clarify" and repeat_proposal(text)):
            return Choice(language, case.draft, "confirming", CONFIRM[active][language])
        if intent.kind in ("deny", "clarify"):
            return Choice(language, {}, "waiting", CANCELLED[language])
    if not active and case.reason_code in ("COD_NOT_READY", "CUSTOMER_REFUSED"):
        if intent.kind in ("affirm", "deny", "language", "clarify"):
            # Both openings offer two options. "Yes" alone cannot select either one.
            questions = COD_RESCHEDULE if case.reason_code == "COD_NOT_READY" and not prepaid_allowed else QUESTIONS[case.reason_code]
            return Choice(language, {}, "waiting", questions[language])
    return None


def save_choice(chat, case, step, *, raw_text=None):
    """Reject stale decisions under the same database lock used by STOP and takeover."""
    with chat.db.transaction():
        current = chat.get(case.id, lock=True)
        if not current.agent_can_reply or current.proposal_version != case.proposal_version:
            return False
        turn = chat.record_reply(case.id, masked_text="[DELIVERY CHOICE]", language=step.language, raw_text=raw_text)
        if not turn:
            return False
        if step.question is None:
            chat._event(case.id, "choice_confirmation_received")
            return True
        if not chat.record_question(case.id, reply_to=turn, masked_text=step.question):
            raise RuntimeError("Delivery question could not be saved.")
        chat.db.execute("""
            UPDATE ndr.conversations SET draft=%s, state=%s, proposal_version=proposal_version+1
            WHERE id=%s
        """, (Jsonb(step.draft), step.state, case.id))
        if step.state == "handoff":
            chat._event(case.id, "payment_review_requested")
        elif step.draft:
            chat._event(case.id, step.draft["kind"] + "_proposed")
        else:
            chat._event(case.id, "choice_requested")
        return True

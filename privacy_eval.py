"""Offline privacy coverage check. All examples are invented."""
from pathlib import Path

from intents import interpret_reply
from privacy import protect


# Fixed development set, kept separate from the original positive controls.
PARAPHRASES = {
    "en": (
        "Could you come a little later?", "Would next week work?",
        "I missed the call, can you still come?", "Any time after lunch is fine",
        "Can I pay by card instead?", "Please don't send it back",
        "I won't be around tomorrow", "Can I pick it up myself?",
    ),
    "hi": (
        "थोड़ी देर बाद आ सकते हैं?", "अगले हफ्ते हो पाएगा?",
        "कॉल छूट गई थी, अब आ सकते हैं?", "खाने के बाद कभी भी ठीक है",
        "कार्ड से दे सकता हूँ?", "इसे वापस मत भेजिए",
        "कल मैं नहीं रहूँगा", "क्या मैं खुद लेने आ सकता हूँ?",
    ),
    "hinglish": (
        "Thoda late aa sakte ho?", "Next week chalega kya?",
        "Call miss ho gaya tha, ab aa sakte ho?", "Lunch ke baad kabhi bhi chalega",
        "Card se de sakta hoon?", "Wapas mat bhejna please",
        "Kal main nahi milunga", "Khud lene aa sakta hoon kya?",
    ),
    "ta": (
        "கொஞ்சம் தாமதமாக வர முடியுமா?", "அடுத்த வாரம் முடியுமா?",
        "அழைப்பைத் தவறவிட்டேன், இப்போது வர முடியுமா?", "சாப்பிட்ட பிறகு எப்போது வந்தாலும் சரி",
        "கார்டில் பணம் கொடுக்கலாமா?", "தயவுசெய்து திருப்பி அனுப்ப வேண்டாம்",
        "நாளை நான் இருக்க மாட்டேன்", "நானே வந்து வாங்கலாமா?",
    ),
}

# Positive controls show that the gate can allow an unresolved, reviewed phrase.
REVIEWED = {
    "en": "next monday", "hi": "कल मत भेजना",
    "hinglish": "kal mat bhejna", "ta": "நாளை வேண்டாம்",
}
PRIVATE = {
    "en": ("Nila", "Flat 8, Example Road", "123456", "90000 00000"),
    "hi": ("नीला", "मकान ८ गली", "१२३४५६", "९०००० ०००००"),
    "hinglish": ("Neela", "gali mein ghar", "123456", "90000 00000"),
    "ta": ("நிலா", "வீடு ௮ தெரு", "௧௨௩௪௫௬", "௯௦௦௦௦ ௦௦௦௦௦"),
}
TRACKING = "TEST-ZX-88"
SITUATIONS = ("later arrival", "next week", "missed call", "after lunch",
              "card payment", "keep parcel", "unavailable tomorrow", "self pickup")


def sensitive_cases(language):
    for phrase in (REVIEWED[language], PARAPHRASES[language][0].removesuffix("?"),
                   PARAPHRASES[language][3]):
        for detail in (*PRIVATE[language], TRACKING):
            yield f"{phrase} {detail}", {"awb": TRACKING}
        # Isolate each override using text that the gate normally accepts.
        yield phrase, {"awb": TRACKING, "address_context": True}
        yield phrase, {"awb": phrase.split()[0]}
        yield phrase, {"awb": TRACKING, "name": phrase.split()[0]}


def eligible(text):
    return (interpret_reply(text).kind == "clarify"
            and protect(text, awb=TRACKING).model_text is not None)


def measure(language):
    examples = PARAPHRASES[language]
    unclear = sum(interpret_reply(text).kind == "clarify" for text in examples)
    allowed = sum(eligible(text) for text in examples)
    control = int(eligible(REVIEWED[language]))
    private = list(sensitive_cases(language))
    exposed = sum(protect(text, **context).model_text is not None for text, context in private)
    return len(examples), unclear, allowed, control, len(private), exposed


def report():
    lines = [
        "# Privacy gate evaluation", "",
        "These 32 examples informed the timing rules. Treat this as a repeatable check on familiar inputs. "
        "Each language covers timing, missed calls, payment, keeping a parcel and pickup. "
        "We count a new phrase as eligible only when the rules ask for clarification and the "
        "privacy gate provides model text. Reviewed phrases are separate checks. "
        "Private examples go directly to the gate even if rules could handle them.", "",
        "| Language | New phrases | Need clarification | New phrases eligible | Reviewed eligible "
        "| Private checks | Private allowed |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ]
    rows = {language: measure(language) for language in PARAPHRASES}
    totals = tuple(map(sum, zip(*rows.values())))
    for label, counts in [*rows.items(), ("Total", totals)]:
        lines.append(f"| {label} | " + " | ".join(map(str, counts)) + " |")
    local = [
        f"- {language}, {situation} → `{intent.kind}`"
        for language, examples in PARAPHRASES.items()
        for situation, text in zip(SITUATIONS, examples, strict=True)
        if (intent := interpret_reply(text)).kind != "clarify"
    ]
    lines.extend([
        "", f"Of {totals[1]} examples needing clarification, {totals[2]} could provide fixed labels to a model. "
        f"The gate allowed {totals[5]} of {totals[4]} private checks.", "",
        "## Messages classified before the gate", "",
        "Review these labels for mistakes. A missed call should not trigger a discount warning. "
        "Unavailability must never be treated as a preferred delivery date. "
        "This test stops at classification and performs no shipment changes.", "",
        *(local or ["All new phrases required clarification."]), "",
        "## Limits", "",
        "Each language has one original reviewed phrase and two timing examples for private checks. "
        "Private checks cover unrecognised names, addresses, "
        "pincodes, phones, tracking IDs, address context and overlaps with a known name or tracking ID.", "",
        "These are invented examples outside the 300-chat replay. They measure eligibility only. "
        "They cannot predict real traffic, prove complete privacy or measure model accuracy. "
        "Keep blocked messages local and ask a focused question or offer desk help. "
        "Reproduce with `python privacy_eval.py`. No network, database or model is needed.", "",
    ])
    return "\n".join(lines)


if __name__ == "__main__":
    summary = report()
    Path(__file__).with_name("docs").joinpath("privacy_eval.md").write_text(summary, encoding="utf-8")
    print(summary)

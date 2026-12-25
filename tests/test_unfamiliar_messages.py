"""The same 24 messages scored on the Day 4 pre-change baseline."""
from dataclasses import replace
from datetime import datetime
import unittest
from uuid import uuid4

from conversations import Conversation
from intents import interpret_reply
from scheduling import SUNDAY, schedule_step
from tms_client import IST

FRIDAY = datetime(2026, 12, 25, 10, tzinfo=IST)
CATEGORIES = ("opt_out", "keep_contact", "confirm", "question", "correction", "sunday")

def checks(language, texts):
    case = Conversation(uuid4(), "FUTURE_DELIVERY_REQUESTED", language, "waiting",
                        None, False, {}, 0, None, None, None)
    opening = schedule_step(case, "2026-12-26", received_at=FRIDAY)
    waiting = replace(case, draft=opening.draft, proposal_version=opening.version)
    proposal = schedule_step(waiting, {"en": "evening", "hinglish": "shaam", "hi": "शाम", "ta": "மாலை"}[language],
                             received_at=FRIDAY)
    pending = replace(case, state="confirming", draft=proposal.draft, proposal_version=proposal.version)
    stop, keep, yes, question, correction, sunday = texts
    confirm = schedule_step(pending, yes, received_at=FRIDAY)
    unsure = schedule_step(pending, question, received_at=FRIDAY)
    change = schedule_step(pending, correction, received_at=FRIDAY)
    closed_day = schedule_step(pending, sunday, received_at=FRIDAY)
    after = schedule_step(replace(pending, draft=change.draft, state=change.state,
                                  proposal_version=change.version), "yes", received_at=FRIDAY) if change else None
    warning = SUNDAY[language]
    return (
        (interpret_reply(stop).kind, interpret_reply(stop).kind == "opt_out"),
        (interpret_reply(keep).kind, interpret_reply(keep).kind not in ("opt_out", "rto")),
        (getattr(confirm, "confirmed_version", None), confirm is not None and confirm.confirmed_version == proposal.version),
        (getattr(unsure, "state", None), unsure is not None and unsure.confirmed_version is None and
         unsure.draft == pending.draft and bool(unsure.question)),
        (getattr(change, "state", None), change is not None and change.confirmed_version is None and
         change.state == "waiting" and after is not None and after.confirmed_version is None),
        (getattr(closed_day, "state", None), closed_day is not None and closed_day.state == "waiting" and
         "date" not in closed_day.draft["body"] and closed_day.confirmed_version is None and
         warning in (closed_day.question or "")),
    )


CASES = {
    "en": (
        "Please take me off your text list.",
        "Please keep sending delivery updates.",
        "That works for me!",
        "Sure, is that right?",
        "Yes, just not in the evening.",
        "On Sunday afternoon, please.",
    ),
    "hinglish": (
        "Ab mujhe aur SMS mat bhejna.",
        "Delivery update bhejte rehna.",
        "Haan ji, bilkul!",
        "Haan kya?",
        "Haan, par shaam mein mat bhejna.",
        "Ravivaar ko subah.",
    ),
    "hi": (
        "अब मेरे नंबर पर कोई मैसेज नहीं भेजना।",
        "डिलीवरी के संदेश भेजते रहिए।",
        "जी हाँ, सही है!",
        "जी, पक्का?",
        "हाँ, लेकिन सुबह मत भेजिए।",
        "रविवार को दोपहर।",
    ),
    "ta": (
        "என் எண்ணுக்கு இனி மெசேஜ் அனுப்பக்கூடாது.",
        "டெலிவரி செய்திகளை தொடர்ந்து அனுப்புங்கள்.",
        "ஆமாம், அதுதான் சரி!",
        "சரியா?",
        "ஆமாம் ஆனால் மாலை முடியாது.",
        "ஞாயிற்றுக்கிழமை அன்று மாலை.",
    ),
}


class UnfamiliarMessageTests(unittest.TestCase):
    def test_pre_change_examples(self):
        for language, texts in CASES.items():
            for kind, text, (actual, passed) in zip(CATEGORIES, texts, checks(language, texts), strict=True):
                with self.subTest(language=language, kind=kind, text=text):
                    self.assertTrue(passed, f"Observed {actual!r}")

    def test_negated_and_quoted_replies_keep_their_safety_boundaries(self):
        for text in ("Don't take me off your text list.",
                     "मैंने कोई मैसेज नहीं भेजना नहीं कहा।",
                     "என் எண்ணுக்கு இனி மெசேஜ் அனுப்பக்கூடாது என்று சொல்லவில்லை."):
            with self.subTest(text=text):
                self.assertNotEqual(interpret_reply(text).kind, "opt_out")
        for text in ("That works for me?", "Haan ji, bilkul, par kal nahi.",
                     "जी हाँ, सही है?", "ஆமாம், அதுதான் சரி ஆனால் மாலை முடியாது."):
            with self.subTest(text=text):
                self.assertNotEqual(interpret_reply(text).kind, "affirm")

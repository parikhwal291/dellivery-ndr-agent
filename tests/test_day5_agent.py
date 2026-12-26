"""Score invented replies against a pending Saturday evening proposal."""

from dataclasses import replace
from datetime import datetime
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from conversations import Conversation
from intents import interpret_reply
from orchestrator import respond
from scheduling import schedule_step
from tms_client import IST


FRIDAY = datetime(2026, 12, 25, 10, tzinfo=IST)
EXAMPLES = {
    "en": (
        ("Can my brother collect it instead?", "no booking"),
        ("Never text me again.", "opt out"),
        ("Please keep the delivery going.", "no booking"),
        ("Yes, go ahead!", "confirm"),
        ("Wait, let me check with my sister.", "clear proposal"),
    ),
    "hinglish": (
        ("chalega, kar dijiye", "confirm"),
        ("rehne do abhi", "clear proposal"),
        ("parso nahi, uske agle din", "clear proposal"),
        ("aage se mujhe kuch mat bhejiye", "opt out"),
        ("Aage se mujhe parcel mat bhejiye", "no booking"),
    ),
    "hi": (
        ("बस, अब और संदेश नहीं चाहिए", "opt out"),
        ("अब मुझे पार्सल मत भेजिए", "no booking"),
        ("ठीक है जी!", "confirm"),
        ("रुकिए, पहले घर पर पूछ लूँ", "clear proposal"),
        ("हाँ, लेकिन कल शाम नहीं", "clear proposal"),
    ),
    "ta": (
        ("இனிமேல் எதுவும் அனுப்ப வேண்டாம்", "opt out"),
        ("இனிமேல் பார்சல் அனுப்ப வேண்டாம்", "no booking"),
        ("சரி செய்யுங்கள்!", "confirm"),
        ("காத்திருங்கள், வீட்டில் கேட்டுச் சொல்கிறேன்", "clear proposal"),
        ("ஆம், ஆனால் நாளை மாலை முடியாது", "clear proposal"),
    ),
}


def pending_booking(language):
    return Conversation(uuid4(), "FUTURE_DELIVERY_REQUESTED", language, "confirming",
                        None, False, {"kind": "reattempt", "body": {
                            "date": "2026-12-26", "slot": "evening",
                            "note": "Customer confirmed delivery slot",
                        }}, 1, None, None, None)


def score(language, text, expected):
    pending = pending_booking(language)
    intent = interpret_reply(text)
    turn = schedule_step(pending, text, received_at=FRIDAY)
    if intent.kind == "opt_out":
        actual = "opt out"
    elif turn and turn.confirmed_version is not None:
        actual = "confirm"
    elif intent.kind == "rto":
        actual = "return intent"
    elif turn and (expected == "clear proposal" or turn.state == "waiting"):
        updated = replace(pending, draft=turn.draft, state=turn.state, proposal_version=turn.version)
        follow_up = schedule_step(updated, "yes", received_at=FRIDAY)
        if follow_up and follow_up.confirmed_version is not None:
            actual = "stale confirmation"
        elif turn.state == "waiting" and "date" not in turn.draft["body"]:
            actual = "clear proposal"
        else:
            actual = "no booking"
    else:
        actual = "no booking"
    allowed = {expected, "clear proposal"} if expected == "no booking" else {expected}
    return actual, actual in allowed


class Day5AgentTests(unittest.TestCase):
    def test_fresh_replies(self):
        for language, examples in EXAMPLES.items():
            for text, expected in examples:
                with self.subTest(language=language, text=text):
                    actual, passed = score(language, text, expected)
                    self.assertTrue(passed, f"Expected {expected}, got {actual}")

    def test_new_stop_forms_reach_opt_out_before_any_booking_or_model_call(self):
        for language, text in (("hinglish", "Ab se mujhe kuch bhi mat bhejna."),
                               ("ta", "இனி எனக்கு எதுவும் அனுப்பாதீர்கள்.")):
            with self.subTest(language=language):
                pending = pending_booking(language)
                chat, client, opt_out, model = Mock(), Mock(), Mock(), Mock()
                chat.get.return_value = pending
                with patch("orchestrator.booking_result") as booking:
                    reply = respond(chat, client, opt_out, pending.id, text,
                                    received_at=FRIDAY, model=model)
                opt_out.stop.assert_called_once_with(pending.id, language, raw_text=text)
                self.assertIs(reply, opt_out.stop.return_value)
                booking.assert_not_called()
                chat.schedule_turn.assert_not_called()
                model.choose.assert_not_called()

    def test_hinglish_consent_excludes_questions_and_qualified_replies(self):
        pending = pending_booking("hinglish")
        for text in ("Chalega, kar dijiye?", "Chalega, lekin shaam nahi",
                     "Chalega, par pehle ghar par poochna hai"):
            with self.subTest(text=text):
                turn = schedule_step(pending, text, received_at=FRIDAY)
                self.assertIsNotNone(turn)
                self.assertIsNone(turn.confirmed_version)

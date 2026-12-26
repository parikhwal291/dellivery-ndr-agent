from dataclasses import replace
from contextlib import nullcontext
from unittest import TestCase
from unittest.mock import Mock, patch

from intents import interpret_reply
from openings import opening_message
from orchestrator import respond
from payment_returns import choice_step
from reattempts import BookingConflict, WRITERS
from tests.test_day5_agent import FRIDAY, pending_booking


class BrandPolicyTests(TestCase):
    def test_formal_brand_opens_in_supported_language_without_prepaid(self):
        text = opening_message("COD_NOT_READY", "ta", brand="Demo Formal")
        self.assertTrue(text.startswith("Good day."))
        self.assertNotIn("pay online", text)

    def test_formal_brand_blocks_typed_prepaid_and_stale_prepaid_confirmation(self):
        pending = replace(pending_booking("en"), reason_code="COD_NOT_READY", brand="Demo Formal",
                          draft={"kind": "payment-mode", "body": {"mode": "prepaid"}})
        for text in ("pay online", "online", "yes"):
            with self.subTest(text=text):
                step = choice_step(pending, text, interpret_reply(text))
                self.assertEqual(step.state, "waiting")
                self.assertEqual(step.draft, {})
                self.assertTrue(step.question)
        default = replace(pending, brand="Demo")
        self.assertEqual(choice_step(default, "pay online", interpret_reply("pay online")).draft["kind"],
                         "payment-mode")

    def test_formal_brand_restricts_language_but_stop_still_works_in_tamil(self):
        case = replace(pending_booking("en"), brand="Demo Formal")
        chat, tms, opt_out = Mock(), Mock(), Mock()
        chat.get.return_value = case
        with patch("orchestrator.safety_reply") as notice, patch("orchestrator.booking_result") as write:
            respond(chat, tms, opt_out, case.id, "தமிழ்", received_at=FRIDAY)
            notice.assert_called_once()
            write.assert_not_called()
            respond(chat, tms, opt_out, case.id, "இனிமேல் எதுவும் அனுப்ப வேண்டாம்", received_at=FRIDAY)
        opt_out.stop.assert_called_once()

    def test_writer_blocks_formal_prepaid_before_saving_or_sending(self):
        case = replace(pending_booking("en"), draft={"kind": "payment-mode", "body": {"mode": "prepaid"}})
        db, courier = Mock(), Mock()
        db.transaction.return_value = nullcontext()
        db.execute.return_value.fetchone.return_value = None
        writer = WRITERS["payment-mode"](db, courier)
        row = ("demo", "confirming", case.proposal_version, case.draft, None, False, "Demo Formal")
        with patch.object(writer, "_case", return_value=row), patch.object(writer, "_require_idle_connection"):
            with self.assertRaises(BookingConflict):
                writer.confirm(case.id, case.proposal_version)
        self.assertEqual(db.execute.call_count, 1)
        courier.write_action.assert_not_called()

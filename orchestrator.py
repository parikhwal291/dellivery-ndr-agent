"""Shared chat decisions. The caller supplies the authenticated TMS client and database."""
from address_flow import address_step, initial_address, save_address_turn
from booking_flow import booking_result
from brand_policy import policy_for
from gemini import validated_timing
from intents import interpret_reply
from payment_returns import choice_step, save_choice
from poll_ndrs import save_reports
from privacy import clock_signal, protect
from safety_flow import safety_kind, safety_reply
from scheduling import is_date_reply
from tms_client import IST


HELP = {
    "en": "Which delivery detail would you like to change?",
    "hi": "आप डिलीवरी में क्या बदलना चाहते हैं?",
    "hinglish": "Aap delivery mein kya badalna chahenge?",
    "ta": "டெலிவரியில் எதை மாற்ற விரும்புகிறீர்கள்?",
}


def start_chat(chat, client, awb, report, row, outreach):
    """Start once, or reconnect to a known action even if its report has closed."""
    if report:
        save_reports(chat.db, chat.account, [report])
        cid, opening = chat.start(report.ndr_id, courier_remark=row.get("courier_remark"),
                                  initial_draft=initial_address(row))
    else:
        saved = chat.db.execute("""
            SELECT c.id FROM ndr.conversations c
            JOIN ndr.shipments s USING (account_ref,awb)
            LEFT JOIN ndr.opt_outs o USING (account_ref,customer_ref)
            WHERE c.account_ref=%s AND c.awb=%s
              AND (o.customer_ref IS NOT NULL OR c.state IN ('pending','resolved'))
            ORDER BY (c.state='pending') DESC, c.attempted_at DESC LIMIT 1
        """, (chat.account, awb)).fetchone()
        if not saved:
            return None
        cid, opening = saved[0], None

    case = chat.get(cid)
    if case.agent_can_reply and case.reminder_due_at:
        outreach.schedule((chat.account, cid), case.reminder_due_at)
    if not opening:
        opening = booking_result(chat, client, case, reconnect=True)
    return cid, opening


def respond(chat, client, opt_outs, cid, text, *, received_at, model=None, expected_version=None,
            retain_original=True):
    """Return one customer-visible message or silence after all synchronous work."""
    case = chat.get(cid)
    if case.blocked:
        return None
    raw_text = text if retain_original else None
    intent = interpret_reply(text)
    if intent.kind == "opt_out":
        return opt_outs.stop(cid, intent.language, raw_text=raw_text)
    if expected_version is not None and case.proposal_version != expected_version:
        return None

    if case.agent_can_reply:
        policy = policy_for(case.brand)
        if intent.language and intent.language not in policy.languages:
            return safety_reply(chat, case, policy.language(case.language), "brand_language", raw_text=raw_text)
        # Only the date parser can tell a displayed date from other numeric input.
        # A house number like 12/3 in an address conversation stays with that flow.
        explicit_date = (is_date_reply(text) and case.draft.get("kind") != "address"
                         and case.reason_code != "ADDRESS_ISSUE")
        choice = None if explicit_date else choice_step(case, text, intent)
        kind = safety_kind(case, intent, text)
        if explicit_date and kind == "clarification":
            kind = None  # The calendar can resolve this without asking the model.
        label = None
        # Keep address replies, clear local decisions and pending writes away from the provider.
        if (not explicit_date and intent.kind == "clarify"
                and case.reason_code != "ADDRESS_ISSUE" and case.draft.get("kind") != "address"
                and not (choice and choice.state == "confirming")
                and ((kind == "clarification" and model is not None) or any(c.isdecimal() for c in text))):
            awb, previous = chat.db.execute("""
                SELECT awb, (SELECT event_code FROM ndr.timeline_events
                    WHERE conversation_id=c.id ORDER BY id DESC LIMIT 1)
                FROM ndr.conversations c WHERE id=%s AND account_ref=%s
            """, (cid, chat.account)).fetchone()
            signal = protect(text, awb=awb).model_text
            if signal:
                numeric = clock_signal(signal) is not None
                today = received_at.astimezone(IST).date() if numeric else None
                if numeric:
                    kind, label = "clarification", "DATE"
                if model is not None and previous != "clarification":
                    # No transaction or row lock while waiting for the provider.
                    result = model.choose(signal, today=today) if numeric else model.choose(signal)
                    result = validated_timing(signal, result, today)
                    if result and result["intent"] == "PROPOSE":
                        step = chat.schedule_turn(cid, text, received_at=received_at,
                                                  expected_version=case.proposal_version, raw_text=raw_text,
                                                  suggestion=f"{result['date']} {result['slot']}")
                        # This model turn may only propose. A separate customer confirmation writes.
                        return step.question if step else None
                    if result:
                        label = result["intent"]
        # A short "online" can answer the COD opening even when generic rules are unsure.
        if kind and not (kind == "clarification" and choice and choice.state == "confirming"):
            return safety_reply(chat, case, intent.language, kind, label=label, raw_text=raw_text)

        if choice is not None:
            if not save_choice(chat, case, choice, raw_text=raw_text):
                return None
            if choice.question:
                return choice.question
            return booking_result(chat, client, case, confirmed_version=case.proposal_version)

        address = address_step(case, text, client.serviceable)
        if address is not None:
            if not save_address_turn(chat, case, address, raw_text=raw_text):
                return None
            if address.question:
                return address.question
            return booking_result(chat, client, case, confirmed_version=case.proposal_version)

        step = chat.schedule_turn(cid, text, received_at=received_at,
                                  expected_version=case.proposal_version, raw_text=raw_text)
        if step is not None:
            if step.confirmed_version is None:
                return step.question
            return booking_result(chat, client, case, confirmed_version=step.confirmed_version)

    if case.state in ("new", "closed", "resolved"):
        return None
    awb = chat.db.execute("SELECT awb FROM ndr.conversations WHERE id=%s", (cid,)).fetchone()[0]
    protected = protect(text, awb=awb, address_context=case.reason_code == "ADDRESS_ISSUE"
                        or case.draft.get("kind") == "address" or intent.kind == "address_update")
    turn = chat.record_reply(cid, masked_text=protected.history, language=intent.language, raw_text=raw_text)
    if turn and case.state == "pending":
        return booking_result(chat, client, case)
    question = HELP.get(intent.language or case.language, HELP["en"])
    if turn and chat.record_question(cid, reply_to=turn, masked_text=question):
        return question
    return None

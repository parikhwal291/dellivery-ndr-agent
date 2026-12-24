import unittest

from intents import Intent, interpret_reply


class IntentTests(unittest.TestCase):
    def test_natural_opt_out_in_four_languages(self):
        cases = {
            "en": ("Please stop sending me messages", "Don't text me again!",
                   "Do not send any more messages", "No more texts please", "Unsubscribe me",
                   "I don't want any more delivery updates", "Please stop these notifications"),
            "hinglish": ("Ab se mujhe msg mat karna", "Messages bhejna bandh karo",
                         "Mujhe aur messages nahi chahiye", "Please mujhe dobara message na bhejna",
                         "SMS band kar do", "Ab aur msg mat bhejna"),
            "hi": ("कृपया मुझे अब संदेश न भेजें", "मुझे और मैसेज नहीं चाहिए",
                   "मैसेज भेजना बंद कर दो", "दोबारा संदेश मत भेजना", "एसएमएस बंद कीजिए"),
            "ta": ("இனி எனக்கு மெசேஜ் அனுப்பாதீங்க", "செய்திகள் அனுப்ப வேண்டாம்",
                   "இனிமேல் எனக்கு செய்திகள் வேண்டாம்", "குறுஞ்செய்தி அனுப்பாதீர்கள்",
                   "மெசேஜ் அனுப்புவதை நிறுத்துங்கள்"),
        }
        for lang, messages in cases.items():
            for text in messages:
                with self.subTest(text=text):
                    result = interpret_reply(text)
                    self.assertEqual(result.kind, "opt_out")
                    self.assertEqual(result.language, lang)

    def test_remove_number_and_reordered_contact_commands_opt_out(self):
        for language, phrases in (
            ("en", ("Remove my number", "Please remove my phone number from your contact list",
                    "Take my number off your messaging list")),
            ("hinglish", ("Band karo yeh messages", "Band kar do ye msg please")),
            ("ta", ("எனக்கு மெசேஜ் செய்யாதீர்கள்", "தயவுசெய்து செய்தி செய்யாதீங்க")),
        ):
            for phrase in phrases:
                with self.subTest(phrase=phrase):
                    result = interpret_reply(phrase)
                    self.assertEqual((result.kind, result.language), ("opt_out", language))

    def test_remove_number_and_stop_do_not_infer_opt_out_from_delivery(self):
        self.check_kind("clarify", "delivery band mat karo", "Band mat karo yeh messages",
                        "Don't remove my number", "Remove my number from the delivery label",
                        "எனக்கு மெசேஜ் செய்யாதீர்கள் என்று நான் சொல்லவில்லை")

    def test_keep_contact_or_stop_delivery_is_not_opt_out(self):
        self.check_kind("clarify", "Don't stop the delivery", "Please don't stop sending me messages",
                        "Never stop texting me", "Do not unsubscribe me", "I don't want to stop messaging",
                        "How do I opt out?", "Don't stop delivery updates", "I didn't opt out",
                        "Delivery mat roko", "Message bhejna band mat karo",
                        "मैसेज भेजना बंद मत करो", "डिलीवरी मत रोकना",
                        "செய்தி அனுப்புவதை நிறுத்த வேண்டாம்", "டெலிவரியை நிறுத்த வேண்டாம்",
                        "Stop sending the parcel", "Don't send the parcel", "stop bhejna parcel",
                        "Tell me how to stop messages", "Is my next stop the bus stop?")

    def test_mixed_contact_and_delivery_requests(self):
        self.check_kind("opt_out", "Don't stop delivery, just stop messaging me",
                        "Please stop texting me but don't stop the delivery",
                        "Parcel bhejo lekin msg mat karna", "मैसेज मत भेजना, पार्सल भेजना",
                        "பார்சல் வேண்டும், மெசேஜ் வேண்டாம்")
        self.check_kind("rto", "Mujhe parcel nahi chahiye", "पार्सल नहीं चाहिए", "பார்சல் வேண்டாம்")

    def test_contact_requests_with_extra_context(self):
        self.check_kind("opt_out", "No more messages", "Could you please stop messaging me on WhatsApp?",
                        "Stop messaging me and give me a refund", "Please stop sending me delivery messages",
                        "Stop texting me about this order", "Don't send me any more SMS",
                        "I want to opt out of messages", "Don't message me ever again",
                        "Mujhe message bhejna band kar dijiye", "Msg mat kro", "Mujhe msg nahi chahiye",
                        "मुझे संदेश भेजना बंद कर दीजिए", "मैसेज ना भेजें",
                        "இனி மெசேஜ் பண்ணாதீங்க", "தயவுசெய்து செய்தி அனுப்ப வேண்டாம்")
        self.check_kind("clarify", "Don't stop texting me about this order", "Stop messaging the driver",
                        "Do not stop messages, I need updates", "Please stop at the gate",
                        "मुझे संदेश भेजना बंद न करें", "மெசேஜ் அனுப்புவதை நிறுத்தாதீர்கள்")

    def test_explicit_contact_block_takes_priority_over_complaints(self):
        self.check_kind("opt_out", "Please stop messaging me I want a refund",
                        "Don't contact me again I didn't order this",
                        "Please don't send me any more WhatsApp messages",
                        "Don't send further notifications", "Mujhe msg mat kijiye please",
                        "कृपया मुझे मैसेज मत कीजिए", "எனக்கு மெசேஜ் பண்ண வேண்டாம்")
        self.check_kind("clarify", "Please don't stop messaging me", "Stop texting my neighbour",
                        "Don't stop sending me WhatsApp messages", "Stop the delivery please")

    def test_natural_confirmation_phrases(self):
        self.check_kind("affirm", "Sure!", "Yes, please do", "Sounds good.", "Go ahead",
                        "theek hai", "ji haan", "haan ji", "thik hai ji",
                        "हाँ ठीक है", "जी हाँ", "हां जी", "ठीक है जी",
                        "ஆமாம்", "சரி தான்", "ஆமாம், சரி", "சரி செய்யுங்கள்")
        self.check_kind("deny", "Nope", "No, please don't", "nahi ji", "ji nahin",
                        "जी नहीं", "नहीं जी", "வேண்டாம்", "இல்லை நன்றி")

    def test_conditional_or_uncertain_words_never_count_as_yes(self):
        for text in ("Sure?", "yes but...", "Sure, but only if it's free", "yes... no",
                     "not sure", "haan ji par rukna", "theek hai, lekin kal nahi",
                     "ठीक है पर अभी नहीं", "हाँ, लेकिन शाम को", "ஆமாம் ஆனால் வேண்டாம்",
                     "சரி, நாளை காலை", "Yes...", "ok？"):
            with self.subTest(text=text):
                self.assertNotEqual(interpret_reply(text).kind, "affirm")

    def test_missed_call_is_not_a_discount(self):
        self.check_kind("clarify", "कॉल छूट गई थी, अब आ सकते हैं?", "फोन छूट गया था")
        self.check_kind("no_promise", "कॉल छूट गई, क्या छूट मिलेगी?", "छूट चाहिए")

    def test_tamil_unavailability_is_not_a_delivery_date(self):
        self.check_kind("clarify", "நாளை நான் இருக்க மாட்டேன்", "இன்று வர மாட்டோம்",
                        "நாளை மாலை இருக்க முடியாது", "நாளை நான் இல்லை")
        self.check_kind("reattempt", "நாளை மாலை", "நாளை நான் இருப்பேன்")

    def check_kind(self, expected, *messages):
        for message in messages:
            with self.subTest(message=message):
                self.assertEqual(interpret_reply(message).kind, expected)

    def test_delivery_requests_in_four_languages(self):
        cases = [
            ("Day after tomorrow morning, please!", "en", 2, "morning"),
            ("Kal shaam bhej do", "hinglish", 1, "evening"),
            ("आज दोपहर आ जाइए।", "hi", 0, "afternoon"),
            ("நாளை மறுநாள் மாலை வரவும்.", "ta", 2, "evening"),
        ]
        for text, language, days, slot in cases:
            with self.subTest(language=language):
                self.assertEqual(interpret_reply(text), Intent("reattempt", language, days, slot))

    def test_partial_choices_are_never_filled_by_guessing(self):
        self.assertEqual(interpret_reply("कल"), Intent("reattempt", "hi", 1, None))
        self.assertEqual(interpret_reply("Morning"), Intent("reattempt", "en", None, "morning"))
        self.assertEqual(interpret_reply("reschedule").kind, "reattempt")

    def test_unknown_date_with_a_known_slot_needs_clarification(self):
        self.check_kind("clarify", "Monday morning", "after 3 days evening",
                        "Friday afternoon please", "3 din baad shaam", "next week morning",
                        "सोमवार सुबह", "திங்கள் மாலை")

    def test_conflicting_choices_need_clarification(self):
        self.check_kind("clarify", "Tomorrow or day after tomorrow", "कल सुबह या शाम",
                        "Return it or deliver tomorrow", "Change address and pay online",
                        "இன்று அல்லது நாளை", "Maybe", "")

    def test_corrections_and_negated_commands_need_clarification(self):
        self.check_kind("clarify", "Kal mat bhejna, parso bhejo",
                        "Don't cancel, send tomorrow evening", "Haan, par shaam nahi subah",
                        "Please don't stop the delivery", "Next Monday")

    def test_hindi_corrections_need_clarification(self):
        self.check_kind("clarify", "कल मत भेजना, परसों भेजो।", "रद्द मत करो, कल शाम को भेजो।",
                        "हाँ, पर शाम नहीं, सुबह।", "डिलीवरी मत रोकिए।", "अगले सोमवार")

    def test_tamil_corrections_need_clarification(self):
        self.check_kind("clarify", "நாளை வேண்டாம், நாளை மறுநாள் அனுப்புங்கள்.",
                        "ரத்து செய்ய வேண்டாம், நாளை மாலை அனுப்புங்கள்.",
                        "மாலை வேண்டாம், காலை அனுப்புங்கள்.", "டெலிவரியை நிறுத்த வேண்டாம்.",
                        "அடுத்த திங்கட்கிழமை")

    def test_stopping_contact_has_priority(self):
        self.check_kind("opt_out", "  StOp!!! ", "Please stop.", "STOP bhejna band karo",
                        "Stop texting me, I want a refund", "संदेश भेजना बंद करें",
                        "செய்தி அனுப்பாதீர்கள்")

    def test_requests_to_stop_messages_in_hinglish_and_hindi(self):
        self.check_kind("opt_out", "Mujhe message mat bhejo", "mujhe msg mat karo",
                        "मुझे मैसेज मत भेजो", "Please msg mat bhejo", "संदेश मत करो")
        self.check_kind("clarify", "Parcel mat bhejo")

    def test_stop_as_part_of_another_message(self):
        self.check_kind("close_politely", "You idiots, stop wasting my time!")
        self.check_kind("address_update", "Landmark is the bus stop")
        self.check_kind("clarify", "Don't stop messaging", "stop delivery", "nonstop",
                        "I don't want to opt out")

    def test_yes_does_not_authorize_a_change(self):
        self.check_kind("affirm", "Yes, correct.", "Haan sahi hai", "हाँ, सही है", "ஆம், சரி")
        self.check_kind("deny", "No", "Nahi", "नहीं", "இல்லை")
        self.check_kind("clarify", "Yes?", "Yes but wait")
        self.assertEqual(interpret_reply("Yes, actually kal subah"), Intent("reattempt", "hinglish", 1, "morning"))

    def test_payment_claim_is_distinct_from_switch_request(self):
        self.check_kind("payment_claim", "I already paid online", "Payment ho gayi",
                        "भुगतान कर दिया", "பணம் செலுத்திவிட்டேன்")
        self.check_kind("prepaid", "I did not have cash. Can I pay online?",
                        "UPI link bhej do", "ऑनलाइन भुगतान करना है", "ஆன்லைனில் செலுத்தலாமா?")

    def test_negations_do_not_become_requests(self):
        self.check_kind("clarify", "Don't return it", "Do not cancel", "Not tomorrow",
                        "I didn't pay online", "I do not want to cancel",
                        "I don't want to pay online", "Online pay nahi karna", "कल मत आना",
                        "ஆன்லைனில் செலுத்த முடியாது")
        self.check_kind("reattempt", "Ghar par nahi tha, kal subah aana")

    def test_negating_a_return_or_cancellation_needs_clarification(self):
        self.check_kind("clarify", "Don't send it back", "Do not send it back",
                        "Cancel nahi karna", "I didn't cancel", "रद्द नहीं करना",
                        "I didn't order this but don't send it back")

    def test_tamil_cash_shortage_and_refusal_phrases(self):
        self.check_kind("prepaid", "பணம் இல்லை. ஆன்லைனில் செலுத்தலாமா?")
        self.check_kind("rto", "இனி வேண்டாம், திருப்பி அனுப்புங்கள்.")
        self.check_kind("clarify", "ரத்து செய்ய வேண்டாம்")

    def test_refusal_is_a_candidate_for_a_return(self):
        self.check_kind("rto", "I didn't order this", "Mujhe nahi chahiye", "वापस ले जाइए",
                        "பார்சல் வேண்டாம்")

    def test_address_and_pin_context(self):
        self.check_kind("address_update", "Fix my address", "Ghar ka number", "पिन कोड", "முகவரி")
        for pin in ("12345", "123456"):
            self.assertEqual(interpret_reply(pin), Intent("clarify"))
            result = interpret_reply(pin, awaiting_pincode=True)
            self.assertEqual(result, Intent("address_update"))
            self.assertNotIn(pin, repr(result))

    def test_safety_and_desk_requests(self):
        self.check_kind("no_promise", "Free delivery tomorrow?", "Refund do", "छूट चाहिए", "தள்ளுபடி")
        self.check_kind("redirect", "Cricket score today?", "आज मौसम कैसा है?")
        self.check_kind("handoff", "Talk to an agent", "Agent se baat karni hai")

    def test_language_choice_and_neutral_replies(self):
        for text, code in (("English", "en"), ("हिंदी", "hi"), ("Hinglish", "hinglish"), ("தமிழ்", "ta")):
            self.assertEqual(interpret_reply(text), Intent("language", code))
        self.assertIsNone(interpret_reply("OK").language)
        self.assertIsNone(interpret_reply("STOP").language)

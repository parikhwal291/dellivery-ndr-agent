"""Server-owned pilot policies. Unknown brands use the existing defaults."""

from dataclasses import dataclass

LANGUAGE_NAMES = {"en": "English", "hi": "हिंदी", "hinglish": "Hinglish", "ta": "தமிழ்"}


@dataclass(frozen=True)
class BrandPolicy:
    languages: tuple[str, ...] = ("en", "hi", "hinglish", "ta")
    formal: bool = False
    prepaid: bool = True

    def language(self, preferred: str | None) -> str:
        return preferred if preferred in self.languages else self.languages[0]

    def allows(self, action: str) -> bool:
        return action != "payment-mode" or self.prepaid

    @property
    def language_choices(self) -> str:
        return " / ".join(LANGUAGE_NAMES[language] for language in self.languages)


DEMO_BRANDS = {"friendly": "Demo", "formal": "Demo Formal"}
DEFAULT = BrandPolicy()
POLICIES = {DEMO_BRANDS["formal"]: BrandPolicy(("en", "hi"), formal=True, prepaid=False)}


def policy_for(brand: str) -> BrandPolicy:
    return POLICIES.get(brand, DEFAULT)

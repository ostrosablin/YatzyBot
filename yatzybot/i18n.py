from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from aiogram.utils.i18n import I18n


SUPPORTED_LOCALES = ("en", "ru")


def N_(message: str) -> str:
    return message


def normalize_locale(language_code: str | None) -> str:
    if language_code and language_code.lower().startswith("ru"):
        return "ru"
    return "en"


@dataclass(frozen=True, slots=True)
class Translator:
    i18n: I18n
    locale: str

    def gettext(self, message: str, **values: Any) -> str:
        translated = self.i18n.gettext(message, locale=self.locale)
        return translated.format(**values) if values else translated

    def ngettext(
        self, singular: str, plural: str, number: int, **values: Any
    ) -> str:
        translated = self.i18n.gettext(
            singular, plural=plural, n=number, locale=self.locale
        )
        return translated.format(n=number, **values)


class Localizer:
    def __init__(self, path: Path | None = None) -> None:
        self.i18n = I18n(
            path=path or Path(__file__).parent / "locales",
            default_locale="en",
            domain="messages",
        )

    def translator(self, locale: str | None) -> Translator:
        return Translator(self.i18n, normalize_locale(locale))

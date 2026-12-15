from __future__ import annotations

from pathlib import Path
from string import Formatter

from babel.messages.pofile import read_po
from libyatzy import Category, Variant
from yatzybot.catalog import category_label, points_label, variant_label
from yatzybot.events import render_error
from yatzybot.help import help_pages
from yatzybot.i18n import Localizer, normalize_locale
from yatzybot.models import Notice


ROOT = Path(__file__).parent.parent


def placeholders(message: str) -> set[str]:
    return {
        field
        for _, field, _, _ in Formatter().parse(message)
        if field is not None
    }


def test_every_extracted_message_is_translated_with_matching_placeholders() -> None:
    with (ROOT / "yatzybot/locales/messages.pot").open("rb") as template_file:
        template = read_po(template_file)
    with (ROOT / "yatzybot/locales/ru/LC_MESSAGES/messages.po").open("rb") as russian_file:
        russian = read_po(russian_file)
    for entry in template:
        if not entry.id:
            continue
        translated = russian.get(entry.id)
        assert translated is not None, entry.id
        assert not translated.fuzzy, entry.id
        assert translated.string, entry.id
        source_messages = entry.id if isinstance(entry.id, tuple) else (entry.id,)
        translated_messages = (
            translated.string if isinstance(translated.string, tuple) else (translated.string,)
        )
        assert all(translated_messages), entry.id
        expected_placeholders = set().union(
            *(placeholders(message) for message in source_messages)
        )
        for message in translated_messages:
            assert placeholders(message) == expected_placeholders, entry.id


def test_russian_plurals_cover_one_few_many_and_eleven() -> None:
    translator = Localizer().translator("ru")
    assert points_label(1, translator) == "1 очко"
    assert points_label(2, translator) == "2 очка"
    assert points_label(5, translator) == "5 очков"
    assert points_label(11, translator) == "11 очков"
    assert points_label(21, translator) == "21 очко"
    timeout = translator.ngettext(
        "Only the administrator can do this. Retry in {n} minute.",
        "Only the administrator can do this. Retry in {n} minutes.",
        2,
    )
    assert "2 минуты" in timeout


def test_owner_timeout_uses_adaptive_minutes_and_hours() -> None:
    cases = (
        (3599, "60 minutes", "60 минут"),
        (3600, "1 hour", "1 час"),
        (86400, "24 hours", "24 часа"),
        (90061, "26 hours", "26 часов"),
    )
    for seconds, english, russian in cases:
        notice = Notice("owner_only", {"seconds": seconds})
        assert english in render_error(notice, Localizer().translator("en"))
        assert russian in render_error(notice, Localizer().translator("ru"))


def test_dynamic_category_and_variant_labels_are_translated() -> None:
    translator = Localizer().translator("ru")
    assert variant_label(Variant.FORCED_MAXI_YATZY, translator) == (
        "Последовательное Макси Йетзи"
    )
    assert category_label(Category.ONES, translator, Variant.YATZY) == "Единицы"
    assert category_label(Category.ONES, translator, Variant.YAHTZEE) == "Тузы"
    assert category_label(Category.YATZY, translator, Variant.MAXI_YATZY) == "Макси Йетзи"
    assert category_label(Category.FULL_HOUSE, translator, Variant.YATZY) == "Фулл-хаус"


def test_all_help_pages_are_russian_and_keep_html() -> None:
    translator = Localizer().translator("ru")
    for variant in Variant:
        for page in help_pages(variant, translator):
            assert "<b>" in page
            assert "Roll " not in page
            assert "Upper section" not in page


def test_locale_normalization_defaults_to_english() -> None:
    assert normalize_locale("ru-RU") == "ru"
    assert normalize_locale("en-GB") == "en"
    assert normalize_locale("de") == "en"
    assert normalize_locale(None) == "en"

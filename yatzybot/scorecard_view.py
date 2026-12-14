from __future__ import annotations

from html import escape
from unicodedata import combining, east_asian_width

from libyatzy import Category, Scorecard, Variant
from libyatzy.rules import upper_bonus_value

from .catalog import CATEGORY_ICONS, category_label, points_label
from .i18n import Translator


def display_width(text: str) -> int:
    width = 0
    index = 0
    while index < len(text):
        char = text[index]
        if char == "\ufe0f" or combining(char):
            index += 1
            continue
        if text[index + 1 : index + 2] == "\u20e3":
            width += 2
            index += 2
            continue
        if text[index + 1 : index + 3] == "\ufe0f\u20e3":
            width += 2
            index += 3
            continue
        wide = east_asian_width(char) in ("W", "F")
        width += 2 if wide else 1
        if not wide and text[index + 1 : index + 2] == "\ufe0f":
            width += 1
        index += 1
    return width


def _format_row(label: str, value: str, label_width: int, value_width: int) -> str:
    padding = " " * (label_width - display_width(label))
    return f"{label}{padding} {value:>{value_width}}"


def render_scorecard(
    scorecard: Scorecard, variant: Variant, translator: Translator
) -> str:
    labels = {
        category: f"{CATEGORY_ICONS[category]} "
        + category_label(category, translator, variant)
        for category in scorecard.scores
    }
    values = {
        category: "—" if score is None else str(score)
        for category, score in scorecard.scores.items()
    }
    upper_label = "🔼 " + translator.gettext("Upper section")
    upper_value = f"{scorecard.upper_total}/{scorecard.upper_bonus_target}"
    if scorecard.upper_bonus_remaining and not scorecard.upper_bonus_lost:
        delta = scorecard.expected_upper_delta
        if delta:
            upper_value += f" ({delta:+})"
    lower_label = "🔽 " + translator.gettext("Lower section")
    lower_value = str(scorecard.lower_total)
    label_width = max(
        display_width(label) for label in (*labels.values(), upper_label, lower_label)
    )
    value_width = max(
        len(value) for value in (*values.values(), upper_value, lower_value)
    )
    lines: list[str] = []
    for category in scorecard.scores:
        if category == Category.PAIR or (
            variant.yahtzee and category == Category.THREE_OF_A_KIND
        ):
            lines.append("")
        lines.append(
            _format_row(labels[category], values[category], label_width, value_width)
        )
        if category is Category.SIXES:
            lines.append(_format_row(upper_label, upper_value, label_width, value_width))
            bonus_value = scorecard.upper_bonus
            if bonus_value:
                status = translator.gettext("✅ Bonus +{amount}", amount=bonus_value)
            elif scorecard.upper_bonus_lost:
                status = translator.gettext("↘️ Bonus is no longer achievable")
            else:
                status = translator.gettext(
                    "🎯 {points} to bonus +{amount}",
                    points=points_label(scorecard.upper_bonus_remaining, translator),
                    amount=upper_bonus_value(variant),
                )
            lines.append(status)
    lines.append(_format_row(lower_label, lower_value, label_width, value_width))
    output = [f"<pre>{escape(chr(10).join(lines))}</pre>"]
    if variant.yahtzee:
        output.append(
            translator.gettext(
                "🃏 Yahtzee bonuses · <b>{amount}</b>",
                amount=scorecard.yahtzee_bonus,
            )
        )
    output.append(
        translator.gettext(
            "🏁 Total · <b>{points}</b>",
            points=points_label(scorecard.total, translator),
        )
    )
    return "\n".join(output)

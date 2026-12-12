from __future__ import annotations

from libyatzy import Variant
from libyatzy.rules import upper_bonus_threshold, upper_bonus_value

from .catalog import variant_label
from .i18n import Translator


def help_pages(variant: Variant, tr: Translator) -> list[str]:
    overview = tr.gettext(
        "<b>🎲 {variant}: overview</b>\n"
        "Roll {dice} dice, then keep any of them and reroll the rest. "
        "You have up to three rolls per turn. Afterwards, choose one unused "
        "scoring category, even if it scores zero. A category cannot be reused.\n\n"
        "Tap a die to mark it for reroll, then tap <b>Reroll</b>. "
        "Dice are always sorted to make combinations easy to read. "
        "The game has {rounds} rounds per player; the highest total wins.",
        variant=variant_label(variant, tr),
        dice=variant.dice_count,
        rounds=variant.round_count,
    )
    if variant.forced:
        overview += "\n\n" + tr.gettext(
            "🔀 <b>Forced order:</b> categories must be filled from top to bottom, "
            "starting with the upper section. The upper bonus target is reduced."
        )
    if variant.maxi:
        overview += "\n\n" + tr.gettext(
            "🔁 <b>Saved rerolls:</b> each unused reroll is saved for later turns. "
            "After using the two regular rerolls, saved rerolls are spent automatically."
        )
    upper = tr.gettext(
        "<b>🔼 Upper section</b>\n"
        "Score the sum of dice showing the category's number. For example, "
        "three sixes give 18 points in Sixes.\n\n"
        "Collect at least {target} upper-section points to receive a bonus "
        "of {bonus} points. The scorecard shows your progress and whether "
        "the bonus is still achievable.",
        target=upper_bonus_threshold(variant),
        bonus=upper_bonus_value(variant),
    )
    descriptions = lower_descriptions(variant, tr)
    pages = [overview, upper, descriptions]
    if variant.yahtzee:
        pages.append(
            tr.gettext(
                "<b>🃏 Yahtzee bonus and jokers</b>\n"
                "After scoring a Yahtzee for 50 points, every later Yahtzee "
                "earns a 100-point bonus.\n\n"
                "For a later Yahtzee, first fill the matching upper-section "
                "category if it is free. If it is already filled, choose any "
                "free lower-section category: Full House scores 25, Small "
                "Straight 30, and Large Straight 40. If all lower categories "
                "are full, choose a free upper category for zero points.\n\n"
                "A Yahtzee scored as zero does not enable bonuses or jokers."
            )
        )
    return pages


def lower_descriptions(variant: Variant, tr: Translator) -> str:
    lines = [tr.gettext("<b>🔽 Lower section</b>")]
    if not variant.yahtzee:
        lines.append(
            tr.gettext(
                "👥 <b>One pair / Two pairs:</b> score the sum of the matching "
                "dice; the highest available pairs are used."
            )
        )
        if variant.maxi:
            lines.append(
                tr.gettext("👥×3 <b>Three pairs:</b> three different pairs; score all six dice.")
            )
    kind_score = (
        tr.gettext("the sum of all dice")
        if variant.yahtzee
        else tr.gettext("the sum of the matching dice")
    )
    lines.append(
        tr.gettext(
            "🎲 <b>Three / Four of a kind:</b> at least three or four equal "
            "dice; score {score}.",
            score=kind_score,
        )
    )
    if variant.maxi:
        lines.append(
            tr.gettext("🎲×5 <b>Five of a kind:</b> score the five matching dice.")
        )
    full_house = (
        "25"
        if variant.yahtzee
        else tr.gettext("the sum of the three matching dice and the pair")
    )
    lines.append(
        tr.gettext(
            "🏠 <b>Full house:</b> three of one value and two of another; score {score}.",
            score=full_house,
        )
    )
    if variant.maxi:
        lines.append(
            tr.gettext("🏰 <b>Castle:</b> two sets of three equal dice; score all dice.")
        )
        lines.append(
            tr.gettext("🗼 <b>Tower:</b> four of one value and a pair; score all dice.")
        )
    if variant.yahtzee:
        lines.append(
            tr.gettext(
                "▶️ <b>Small straight:</b> any four sequential dice; 30 points.\n"
                "⏩ <b>Large straight:</b> five sequential dice; 40 points."
            )
        )
    else:
        lines.append(
            tr.gettext(
                "▶️ <b>Small straight:</b> 1-2-3-4-5; 15 points.\n"
                "⏩ <b>Large straight:</b> 2-3-4-5-6; 20 points."
            )
        )
        if variant.maxi:
            lines.append(
                tr.gettext("⏭️ <b>Full straight:</b> 1-2-3-4-5-6; 21 points.")
            )
    lines.append(tr.gettext("🎲 <b>Chance:</b> any hand; score the sum of all dice."))
    yatzy = (
        "Yahtzee"
        if variant.yahtzee
        else "Maxi Yatzy"
        if variant.maxi
        else "Yatzy"
    )
    lines.append(
        tr.gettext(
            "💎 <b>{name}:</b> all dice equal; {points} points.",
            name=tr.gettext(yatzy),
            points=100 if variant.maxi else 50,
        )
    )
    return "\n\n".join(lines)

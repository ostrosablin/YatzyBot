from __future__ import annotations

from libyatzy import Category, Variant

from .i18n import N_, Translator


DICE_FACES = {
    1: "1️⃣",
    2: "2️⃣",
    3: "3️⃣",
    4: "4️⃣",
    5: "5️⃣",
    6: "6️⃣",
}

CATEGORY_ICONS = {
    Category.ONES: "1️⃣",
    Category.TWOS: "2️⃣",
    Category.THREES: "3️⃣",
    Category.FOURS: "4️⃣",
    Category.FIVES: "5️⃣",
    Category.SIXES: "6️⃣",
    Category.PAIR: "👥",
    Category.TWO_PAIRS: "👥👥",
    Category.THREE_PAIRS: "👥×3",
    Category.THREE_OF_A_KIND: "🎲×3",
    Category.FOUR_OF_A_KIND: "🎲×4",
    Category.FIVE_OF_A_KIND: "🎲×5",
    Category.FULL_HOUSE: "🏠",
    Category.CASTLE: "🏰",
    Category.TOWER: "🗼",
    Category.SMALL_STRAIGHT: "▶️",
    Category.LARGE_STRAIGHT: "⏩",
    Category.FULL_STRAIGHT: "⏭️",
    Category.CHANCE: "🎲",
    Category.YATZY: "💎",
}


def variant_label(variant: Variant, translator: Translator) -> str:
    labels = {
        Variant.YATZY: N_("Yatzy"),
        Variant.YAHTZEE: N_("Yahtzee"),
        Variant.FORCED_YATZY: N_("Forced Yatzy"),
        Variant.MAXI_YATZY: N_("Maxi Yatzy"),
        Variant.FORCED_MAXI_YATZY: N_("Forced Maxi Yatzy"),
    }
    return translator.gettext(labels[variant])


def category_label(
    category: Category, translator: Translator, variant: Variant
) -> str:
    if category == Category.ONES:
        if variant.yahtzee:
            return translator.gettext("Aces")
        return translator.gettext("Ones")
    if category == Category.YATZY:
        if variant.yahtzee:
            return translator.gettext("Yahtzee")
        if variant.maxi:
            return translator.gettext("Maxi Yatzy")
        return translator.gettext("Yatzy")
    labels = {
        Category.TWOS: N_("Twos"),
        Category.THREES: N_("Threes"),
        Category.FOURS: N_("Fours"),
        Category.FIVES: N_("Fives"),
        Category.SIXES: N_("Sixes"),
        Category.PAIR: N_("One pair"),
        Category.TWO_PAIRS: N_("Two pairs"),
        Category.THREE_PAIRS: N_("Three pairs"),
        Category.THREE_OF_A_KIND: N_("Three of a kind"),
        Category.FOUR_OF_A_KIND: N_("Four of a kind"),
        Category.FIVE_OF_A_KIND: N_("Five of a kind"),
        Category.FULL_HOUSE: N_("Full house"),
        Category.CASTLE: N_("Castle"),
        Category.TOWER: N_("Tower"),
        Category.SMALL_STRAIGHT: N_("Small straight"),
        Category.LARGE_STRAIGHT: N_("Large straight"),
        Category.FULL_STRAIGHT: N_("Full straight"),
        Category.CHANCE: N_("Chance"),
    }
    return translator.gettext(labels[category])


def place_label(place: int) -> str:
    return {1: "🥇", 2: "🥈", 3: "🥉"}.get(place, f"{place}.")


def final_place_label(
    place: int,
    player_count: int,
    *,
    lowest: bool = False,
    all_tied: bool = False,
) -> str:
    if player_count > 1 and lowest and not all_tied:
        return "🍭"
    if player_count >= 4 and place > 3:
        return "🍭"
    return place_label(place)


def points_label(points: int, translator: Translator) -> str:
    return translator.ngettext("{n} point", "{n} points", points)

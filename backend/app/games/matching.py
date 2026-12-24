"""Find a video game on IGDB by its title, for imports (I-11)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from app.games.client import (
    BUNDLE_GAME_TYPE,
    SEARCH_GAME_TYPES,
    GameData,
    IgdbClient,
    base_conditions,
    clean_search,
)

SEARCH_LIMIT = 50
#: The most IGDB returns at once
PREFIX_LIMIT = 500
#: A game is clearly the best known one with this many times the ratings of its namesakes
CLEARLY_BETTER_KNOWN = 10

#: Whole games first. The rest is only searched when no whole game has the title.
_WHOLE_GAMES = base_conditions(SEARCH_GAME_TYPES, show_adult=True)
_EDITIONS_AND_BUNDLES = [f"(version_parent != null | game_type = {BUNDLE_GAME_TYPE})"]

_PLAIN_START = re.compile(r"[A-Za-z0-9 ]{3,}")
_TITLE_WITH_YEAR = re.compile(r"^(?P<title>.*\S)\s*\((?P<year>\d{4})\)$")
_SHORT_PLATFORM_NAMES = {"pc": "pcmicrosoftwindows"}


class NoGameMatchError(LookupError):
    """No game, or more than one, has this title. The message is shown in the report."""

    def __init__(self, message: str, *, is_ambiguous: bool = False) -> None:
        super().__init__(message)
        self.is_ambiguous = is_ambiguous


def normalize_title(title: str) -> str:
    """Reduce a title to its letters and digits, so "Pokémon: Red" equals "pokemon red"."""
    text = re.sub("[™®©]", "", title).replace("&", " and ")
    # Splits accents from their letters; they are not alphanumeric and drop out below
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text.casefold() if c.isalnum())


def find_platform(game: GameData, platform: str | None) -> str | None:
    """Return IGDB's name of a platform the game is on."""
    wanted = normalize_title(platform or "")
    wanted = _SHORT_PLATFORM_NAMES.get(wanted, wanted)
    return next((name for name in game.platforms if normalize_title(name) == wanted), None)


def _same_title(games: Sequence[GameData], title: str) -> list[GameData]:
    """Return the games with exactly this title, which may end with the release year."""
    wanted = normalize_title(title)
    same = [game for game in games if normalize_title(game.title) == wanted]
    if same or not (match := _TITLE_WITH_YEAR.match(title)):
        return same
    wanted, year = normalize_title(match["title"]), int(match["year"])
    return [
        game
        for game in games
        if normalize_title(game.title) == wanted
        and game.first_release_date is not None
        and game.first_release_date.year == year
    ]


async def _find_title(client: IgdbClient, conditions: list[str], title: str) -> list[GameData]:
    match = _TITLE_WITH_YEAR.match(title)
    text = clean_search(match["title"] if match else title)
    if not normalize_title(text):
        return []
    found = await client.fetch_games(conditions, search=text, limit=SEARCH_LIMIT, cache=None)
    if same := _same_title(found, title):
        return same
    # Short titles ("Inside") can be too common for the search. Punctuation and accents may be
    # written differently ("Zero Dawn - Complete", "Zero Dawn: Complete"), so stop before them.
    start = _PLAIN_START.match(text)
    by_name = await client.fetch_games(
        [*conditions, f'name ~ "{(start[0] if start else text).strip()}"*'],
        sort="total_rating_count desc",
        limit=PREFIX_LIMIT,
        cache=None,
    )
    return _same_title(by_name, title)


def _best_known(games: Sequence[GameData]) -> GameData | None:
    """Return the game with far more ratings than all others, if there is one."""
    first, second = sorted(games, key=lambda game: game.rating_count or 0, reverse=True)[:2]
    is_clear = (first.rating_count or 0) >= CLEARLY_BETTER_KNOWN * max(second.rating_count or 0, 1)
    return first if is_clear else None


async def match_game(
    client: IgdbClient, title: str, platform: str | None
) -> tuple[GameData, str | None]:
    """Return the game with this title, and a note for the report if it was a choice.

    The platform decides between namesakes, then how well known they are. An edition
    ("Hades: Gold Edition") stands for its main game, which IGDB links to.
    """
    found = await _find_title(client, _WHOLE_GAMES, title) or await _find_title(
        client, _EDITIONS_AND_BUNDLES, title
    )
    if len(found) > 1:
        found = [game for game in found if find_platform(game, platform)] or found
    note = None
    if len({game.version_parent or game.igdb_id for game in found}) > 1:
        years = sorted(g.first_release_date.year for g in found if g.first_release_date)
        best = _best_known(found)
        if best is None:
            raise NoGameMatchError(
                f"{len(found)} games have this title ({', '.join(map(str, years)) or 'no dates'})",
                is_ambiguous=True,
            )
        year = f", from {best.first_release_date.year}" if best.first_release_date else ""
        note = f'{len(found)} games are called "{title}". The best known one{year}, was used.'
        found = [best]
    game = found[0] if found else None
    if game and game.version_parent:
        game = (await client.fetch_games_by_id([game.version_parent])).get(game.version_parent)
    if game is None:
        raise NoGameMatchError("No game with this title on IGDB")
    return game, note

"""Find a video game on IGDB by its title, for imports (I-11)."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Sequence

from app.games.client import SEARCH_GAME_TYPES, GameData, IgdbClient, base_conditions, clean_search

SEARCH_LIMIT = 50
#: The most IGDB returns at once
PREFIX_LIMIT = 500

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


async def match_game(client: IgdbClient, title: str, platform: str | None) -> GameData:
    """Return the only game with this title. The platform decides between namesakes."""
    match = _TITLE_WITH_YEAR.match(title)
    text = clean_search(match["title"] if match else title)
    if not text or not normalize_title(text):
        raise NoGameMatchError("No game with this title on IGDB")
    conditions = base_conditions(SEARCH_GAME_TYPES, show_adult=True)
    found = _same_title(
        await client.fetch_games(conditions, search=text, limit=SEARCH_LIMIT, cache=None), title
    )
    if not found:
        # Short titles ("Inside") can be too common for the search
        by_name = await client.fetch_games(
            [*conditions, f'name ~ "{text}"*'],
            sort="total_rating_count desc",
            limit=PREFIX_LIMIT,
            cache=None,
        )
        found = _same_title(by_name, title)
    if not found:
        raise NoGameMatchError("No game with this title on IGDB")
    if len(found) > 1:
        found = [game for game in found if find_platform(game, platform)] or found
    if len(found) > 1:
        years = sorted(g.first_release_date.year for g in found if g.first_release_date)
        raise NoGameMatchError(
            f"{len(found)} games have this title ({', '.join(map(str, years)) or 'no dates'})",
            is_ambiguous=True,
        )
    return found[0]

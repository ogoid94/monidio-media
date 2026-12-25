"""BoardGameGeek's eight subdomains (families of games with their own ranking)."""

from __future__ import annotations

import re
from typing import Literal

type Subdomain = Literal[
    "abstract", "childrens", "customizable", "family", "party", "strategy", "thematic", "wargames"
]

NAMES: dict[Subdomain, str] = {
    "abstract": "Abstract",
    "childrens": "Children's",
    "customizable": "Customizable",
    "family": "Family",
    "party": "Party",
    "strategy": "Strategy",
    "thematic": "Thematic",
    "wargames": "Wargames",
}
#: How the names start in files: "Strategy Games", "strategygames_rank", "War Game Rank", "cgs_rank"
_PREFIXES: dict[str, Subdomain] = {
    "abstract": "abstract",
    "child": "childrens",
    "custom": "customizable",
    "cgs": "customizable",
    "family": "family",
    "party": "party",
    "strategy": "strategy",
    "thematic": "thematic",
    "war": "wargames",
}


def parse_subdomain(text: str) -> Subdomain | None:
    """Return the subdomain a name or column of a file stands for."""
    letters = re.sub(r"[^a-z]", "", text.lower())
    return next((key for prefix, key in _PREFIXES.items() if letters.startswith(prefix)), None)

TEAM_MAPPING = {
    "Hawks": "ATL",
    "Atlanta": "ATL",
    "Celtics": "BOS",
    "Boston": "BOS",
    "Nets": "BKN",
    "Brooklyn": "BKN",
    "Hornets": "CHA",
    "Charlotte": "CHA",
    "Bulls": "CHI",
    "Chicago": "CHI",
    "Cavaliers": "CLE",
    "Cleveland": "CLE",
    "Mavericks": "DAL",
    "Dallas": "DAL",
    "Mavs": "DAL",
    "Nuggets": "DEN",
    "Denver": "DEN",
    "Pistons": "DET",
    "Detroit": "DET",
    "Warriors": "GSW",
    "Golden St.": "GSW",
    "Golden State": "GSW",
    "Rockets": "HOU",
    "Houston": "HOU",
    "Pacers": "IND",
    "Indiana": "IND",
    "Clippers": "LAC",
    "LA Clippers": "LAC",
    "L.A. Clippers": "LAC",
    "Lakers": "LAL",
    "LA Lakers": "LAL",
    "L.A. Lakers": "LAL",
    "Grizzlies": "MEM",
    "Memphis": "MEM",
    "Heat": "MIA",
    "Miami": "MIA",
    "Bucks": "MIL",
    "Milwaukee": "MIL",
    "Timberwolves": "MIN",
    "Minnesota": "MIN",
    "Pelicans": "NOP",
    "New Orleans": "NOP",
    "Knicks": "NYK",
    "New York": "NYK",
    "Thunder": "OKC",
    "Oklahoma City": "OKC",
    "Magic": "ORL",
    "Orlando": "ORL",
    "76ers": "PHI",
    "Philadelphia": "PHI",
    "Suns": "PHX",
    "Phoenix": "PHX",
    "Trail Blazers": "POR",
    "Portland": "POR",
    "Kings": "SAC",
    "Sacramento": "SAC",
    "Spurs": "SAS",
    "San Antonio": "SAS",
    "Raptors": "TOR",
    "Toronto": "TOR",
    "Jazz": "UTA",
    "Utah": "UTA",
    "Wizards": "WAS",
    "Washington": "WAS",
}

ESPN = {
    "GS": "GSW",
    "NY": "NYK",
    "NO": "NOP",
    "SA": "SAS",
    "UTAH": "UTA",
    "WSH": "WAS",
    "PHO": "PHX",
}
CODES = set(TEAM_MAPPING.values())


def team_code(label: str) -> str:
    if not isinstance(label, str):
        raise TypeError("Invalid team name")
    label = label.strip()
    code = ESPN.get(label, TEAM_MAPPING.get(label, label))
    if code in CODES:
        return code
    for alias, abbr in TEAM_MAPPING.items():
        if label.endswith(" " + alias) and (
            TEAM_MAPPING.get(label.removesuffix(" " + alias)) == abbr
            or (label == "Los Angeles " + alias and abbr in ("LAC", "LAL"))
        ):
            return abbr
    raise ValueError(f"Unknown team: {label}")


def optional_code(name):
    try:
        return team_code(name)
    except ValueError:
        return name

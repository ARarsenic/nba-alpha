import logging
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup

from .teams import optional_code

logger = logging.getLogger(__name__)


CTG_HOST = "cleaningtheglass.com"
CTG_BASE = f"https://{CTG_HOST}"


def _ctg_page(url: str, cookie: str, timeout: int):
    # The www redirect strips the session cookie. Authenticate only on the canonical host.
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.netloc not in (CTG_HOST, f"www.{CTG_HOST}"):
        raise ValueError("Unexpected CTG origin")
    response = requests.get(
        parts._replace(netloc=CTG_HOST).geturl(),
        headers={"User-Agent": "Mozilla/5.0"},
        cookies={"sessionid": cookie},
        timeout=timeout,
        allow_redirects=False,
    )
    response.raise_for_status()
    if response.is_redirect:
        raise ValueError("Unexpected CTG redirect")
    return BeautifulSoup(response.text, "html.parser")


def fetch_previews(target_date: str, cookie: str) -> list:
    url = f"{CTG_BASE}/stats/games?date={target_date}"
    all_games = []
    try:
        soup = _ctg_page(url, cookie, timeout=15)
        game_cards = soup.find_all("div", class_="card game")
        for card in game_cards:
            table = card.find("table", class_="unplayed")
            if not table:
                continue
            tbody = table.find("tbody")
            if not tbody:
                continue

            teams_data = []
            preview_url = None
            for row in tbody.find_all("tr"):
                team_td = row.find("td", class_="team_name")
                if team_td:
                    team_name = team_td.get_text(strip=True)
                    stats = row.find_all("td", class_="stat")
                    if len(stats) >= 7:
                        teams_data.append(
                            {
                                "team": optional_code(team_name),
                                "days_rest": stats[0].get_text(strip=True),
                                "record": {
                                    "overall": f"{stats[1].get_text(strip=True)}-{stats[2].get_text(strip=True)}",
                                    "home": f"{stats[3].get_text(strip=True)}-{stats[4].get_text(strip=True)}",
                                    "away": f"{stats[5].get_text(strip=True)}-{stats[6].get_text(strip=True)}",
                                },
                            }
                        )
                period_td = row.find("td", class_="period_string")
                if period_td:
                    a_tag = period_td.find("a", href=True)
                    if a_tag and "game_preview" in a_tag["href"]:
                        preview_url = urljoin(CTG_BASE, a_tag["href"])
            if teams_data and preview_url:
                all_games.append({"teams": teams_data, "preview_url": preview_url})
    except (requests.RequestException, AttributeError, IndexError, ValueError) as e:
        logger.error(f"CleaningTheGlass Fetch Error: {e}")
    return all_games


def _extract_preview_tables(soup, title_keyword):
    h2 = soup.find("h2", string=lambda x: x and title_keyword in x)
    if not h2:
        return {}
    section = h2.find_parent("div", class_="content_section")
    data = {}
    if section:
        tables = section.find_all("table", class_="stat_table")
        for table in tables:
            # 1) Parse headers dynamically
            thead = table.find("thead")
            header_names = []
            if thead:
                header_rows = thead.find_all("tr")
                if header_rows:
                    last_header_row = header_rows[-1]
                    for th in last_header_row.find_all("th"):
                        txt = th.get_text(separator=" ", strip=True)
                        if txt:  # Skip empty headers
                            header_names.append(txt)

            # 2) Parse data rows
            tbody = table.find("tbody")
            rows = tbody.find_all("tr") if tbody else table.find_all("tr")
            for row in rows:
                cells = row.find_all("td")
                if not cells:
                    continue
                team = cells[0].get_text(strip=True)
                # Ignore spacer rows
                if not team and "spacer" in cells[0].get("class", []):
                    continue

                if team:
                    val_cells = [
                        v for v in cells[1:] if "spacer" not in v.get("class", [])
                    ]

                    # If columns align nicely with headers (2 cells for every 1 header: Rank/Value)
                    if header_names and len(val_cells) == len(header_names) * 2:
                        team_data = {}
                        for i, h_name in enumerate(header_names):
                            # Deduplicate header names if they appear twice (e.g. Pts/Play)
                            unique_h = h_name
                            counter = 1
                            while unique_h in team_data:
                                counter += 1
                                unique_h = f"{h_name}_{counter}"

                            rank = val_cells[i * 2].get_text(strip=True)
                            val = val_cells[i * 2 + 1].get_text(strip=True)
                            team_data[unique_h] = {"value": val, "rank": rank}
                        data[team] = team_data
                    else:
                        # Fallback to flat list
                        data[team] = [v.get_text(strip=True) for v in val_cells]
    return data


PREVIEW_SECTIONS = {
    "four_factors": "Four Factors",
    "shooting_frequency": "Shooting: Frequency",
    "shooting_accuracy": "Shooting: Accuracy",
    "halfcourt_putbacks": "Halfcourt and Putbacks",
    "transition": "Transition",
}


def fetch_preview_stats(url: str, cookie: str) -> dict:
    results = {}
    try:
        soup = _ctg_page(url, cookie, timeout=10)

        for key, title in PREVIEW_SECTIONS.items():
            stats = _extract_preview_tables(soup, title)
            if stats:
                results[key] = stats
        if (
            len(results) < len(PREVIEW_SECTIONS)
            and "subscribers only"
            in " ".join(soup.stripped_strings).replace(chr(160), " ").lower()
        ):
            logger.warning(
                "CTG preview has restricted sections. Check session and subscription."
            )
    except (requests.RequestException, AttributeError, IndexError, ValueError) as e:
        logger.error(f"Game Preview Fetch Error for {url}: {e}")
    return results

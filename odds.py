"""Live odds from the-odds-api.com, and bet ratings."""
import json
import re
import unicodedata
import urllib.parse
import urllib.request
from statistics import median

import streamlit as st

BASE = "https://api.the-odds-api.com/v4/sports/"
COLORS = {"Safer": "#00875a", "Risky": "#8d6e63", "Stay away": "#d93025"}
TEAMS = dict(zip(
    "ARI ATL BAL BUF CAR CHI CIN CLE DAL DEN DET GB HOU IND JAX KC LA LAC LV MIA "
    "MIN NE NO NYG NYJ PHI PIT SEA SF TB TEN WAS".split(),
    "Cardinals Falcons Ravens Bills Panthers Bears Bengals Browns Cowboys Broncos Lions "
    "Packers Texans Colts Jaguars Chiefs Rams Chargers Raiders Dolphins Vikings Patriots "
    "Saints Giants Jets Eagles Steelers Seahawks 49ers Buccaneers Titans Commanders".split()))


def key(name):
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", plain.lower())


def api_key():
    try:
        return st.secrets["ODDS_API_KEY"]
    except Exception:
        return None


@st.cache_data(ttl=21600, show_spinner="Getting odds...")  # 6 hours saves free credits
def get(path, **params):
    query = urllib.parse.urlencode({**params, "apiKey": api_key()})
    with urllib.request.urlopen(f"{BASE}{path}?{query}", timeout=20) as response:
        return json.load(response)


def pill(label, note=""):
    st.markdown(f"<span style='background:{COLORS[label]};color:white;padding:4px 12px;"
                f"border-radius:99px;font-weight:700'>{label}</span> &nbsp;{note}",
                unsafe_allow_html=True)


def fight_odds(a, b):
    """Market win chance for each fighter, with the bookmaker's cut removed."""
    events = get("mma_mixed_martial_arts/odds", regions="us", markets="h2h",
                 oddsFormat="decimal")
    for event in events:
        names = {key(event["home_team"]), key(event["away_team"])}
        if names != {key(a), key(b)}:
            continue
        chances = []
        for book in event["bookmakers"]:
            price = {key(o["name"]): o["price"] for o in book["markets"][0]["outcomes"]}
            if key(a) in price and key(b) in price:
                pa, pb = 1 / price[key(a)], 1 / price[key(b)]
                chances.append(pa / (pa + pb))
        if chances:
            return median(chances), 1 - median(chances)


def rate_fighter(model, market, experienced):
    if not experienced:
        return "Stay away", "too little UFC history to judge"
    if market - model > 0.10:
        return "Stay away", "the price is much higher than the model supports"
    if market >= 0.65 and model >= 0.60:
        return "Safer", "a clear favorite in both the odds and the model"
    return "Risky", "a close or underdog pick"


def player_props(team, name, markets):
    """Over/under lines for one player in the team's next game."""
    events = get("americanfootball_nfl/events")  # does not use credits
    nick = TEAMS.get(team, "?")
    event = next((e for e in sorted(events, key=lambda e: e["commence_time"])
                  if e["home_team"].endswith(nick) or e["away_team"].endswith(nick)), None)
    if not event:
        return {}
    data = get(f"americanfootball_nfl/events/{event['id']}/odds", regions="us",
               markets=",".join(markets), oddsFormat="decimal")
    lines = {}
    for book in data.get("bookmakers", []):
        for market in book["markets"]:
            for o in market["outcomes"]:
                if key(o.get("description", "")) == key(name) and o["name"] == "Over":
                    lines.setdefault(market["key"], []).append(o["point"])
    return {m: median(v) for m, v in lines.items()}


def rate_prop(games, line):
    """Rate a prop from how often the player has beaten this line."""
    games = games.tail(10)
    over = (games > line).mean()
    side = "Over" if over >= 0.5 else "Under"
    rate = max(over, 1 - over)
    note = f"{side} {line:g}: hit in {rate:.0%} of the last {len(games)} games"
    agrees = (games.mean() > line) == (side == "Over")
    if len(games) < 6 or rate < 0.6 or not agrees:
        return "Stay away", note
    return ("Safer" if rate >= 0.8 else "Risky"), note

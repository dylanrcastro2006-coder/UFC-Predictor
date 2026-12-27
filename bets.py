"""Dark theme and over/under risk calculator."""
from collections import defaultdict

import pandas as pd
import streamlit as st

import health
import odds
import ufc_predictor as ufc

GREEN, WHITE, RED = "#28d391", "#ffffff", "#ff5c5c"
YARDS = {"Passing yards": "passing_yards", "Passing TDs": "passing_tds",
         "Interceptions thrown": "passing_interceptions", "Rushing yards": "rushing_yards",
         "Rushing attempts": "carries", "Longest rush": "long_rush",
         "Receiving yards": "receiving_yards", "Receptions": "receptions",
         "Longest reception": "long_rec", "Rush + rec yards": "scrimmage",
         "Fantasy points (PPR)": "fantasy_points_ppr"}
TD = ["Anytime TD", "First TD"]
RUN = ["Rushing yards", "Rushing attempts", "Longest rush"]
CATCH = ["Receiving yards", "Receptions", "Longest reception"]
EXTRA = ["Rush + rec yards", "Fantasy points (PPR)"]
NFL = {"QB": ["Passing yards", "Passing TDs", "Interceptions thrown", *RUN, *TD, EXTRA[1]],
       "RB": [*RUN, *CATCH, *TD, *EXTRA], "WR": [*CATCH, *RUN, *TD, *EXTRA]}
NFL["TE"] = NFL["WR"]
BOOK = {"Passing yards": "player_pass_yds", "Passing TDs": "player_pass_tds",
        "Interceptions thrown": "player_pass_interceptions", "Rushing yards": "player_rush_yds",
        "Rushing attempts": "player_rush_attempts", "Longest rush": "player_rush_longest",
        "Receiving yards": "player_reception_yds", "Receptions": "player_receptions",
        "Longest reception": "player_reception_longest", "Anytime TD": "player_anytime_td",
        "First TD": "player_1st_td"}


@st.cache_data(ttl=43200, show_spinner="Loading play-by-play...")
def plays(season):
    """Longest rush, longest catch and touchdown scorers, from play-by-play."""
    longest, scored, first = {}, set(), set()
    for year in (season - 1, season):
        url = ("https://github.com/nflverse/nflverse-data/releases/download/pbp/"
               f"play_by_play_{year}.csv.gz")
        p = pd.read_csv(url, compression="gzip", usecols=[
            "game_id", "week", "play_id", "td_player_id", "receiver_player_id",
            "receiving_yards", "rusher_player_id", "rushing_yards"])
        for who, yards, name in (("rusher_player_id", "rushing_yards", "long_rush"),
                                 ("receiver_player_id", "receiving_yards", "long_rec")):
            for (pid, week), v in p.groupby([who, "week"])[yards].max().items():
                longest[(name, pid, year, week)] = v
        tds = p.dropna(subset=["td_player_id"]).sort_values("play_id")
        scored |= {(r.td_player_id, year, r.week) for r in tds.itertuples()}
        first |= {(r.td_player_id, year, r.week) for r in tds.drop_duplicates("game_id").itertuples()}
    return longest, scored, first


def to_chance(price):  # American odds -> break-even win chance
    return -price / (-price + 100) if price < 0 else 100 / (price + 100)


def compare(risk, key, price=None):
    """Compare our win estimate with the sportsbook's price."""
    price = st.number_input("Sportsbook odds (like -110 or 150)", value=price, step=5,
                            key=key + "price")
    if price is None or abs(price) < 100:
        return
    need, ours = to_chance(price), 1 - risk
    color = GREEN if ours > need + 0.03 else RED if ours < need - 0.03 else WHITE
    verdict = {GREEN: "Possible value", RED: "Overpriced", WHITE: "About fair"}[color]
    st.markdown(f"<b style='color:{color}'>{verdict}:</b> the price needs {need:.0%} to break even; "
                f"our estimate is {ours:.0%}.", unsafe_allow_html=True)


def theme():
    st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Barlow+Condensed:wght@600;700&family=Manrope:wght@400;600;700&display=swap');
.stApp, [data-testid="stHeader"] {background:#0b0d10; color:#fff}
.stApp p, .stApp label, .stApp button, .stApp input, .stApp td, .stApp th {font-family:'Manrope',sans-serif}
.stApp h1, .stApp h2, .stApp h3, .stApp h4, .brand {font-family:'Barlow Condensed',sans-serif!important; color:#fff}
.block-container {max-width:1100px}
.brand {font-size:2.8rem; font-weight:700; color:#28d391!important;
  border-bottom:1px solid #262b31; margin-bottom:8px}
.stTabs [data-baseweb="tab"] p {font-weight:700; font-size:1.05rem}
.stTabs [aria-selected="true"] p {color:#28d391}
[data-testid="stMetric"], [data-testid="stExpander"] details {background:#14181d;
  border:1px solid #262b31; border-radius:16px; padding:12px 16px}
.brand {border:0; margin:0}
.stTabs [data-baseweb="tab-list"] {border-bottom:1px solid #262b31; gap:28px}
.block-container {max-width:1250px; padding-top:3.5rem}
</style>""", unsafe_allow_html=True)


def show(label, results, status=None):
    """results: True/False for each past game where this bet would have won."""
    n = len(results)
    if n < 4:
        return st.info("Not enough past games to rate this bet.")
    # +1 and +2 stop small samples from showing 0% or 100% risk
    risk = 1 - health.adjust(1 - (n - sum(results) + 1) / (n + 2), status)
    word, color = (("Low risk", GREEN) if risk < 0.30 else ("Moderate risk", WHITE)
                   if risk < 0.45 else ("High risk", RED) if risk < 0.60 else ("Very high risk", RED))
    st.markdown(f"<div style='background:#14181d;border:1px solid {color};border-radius:16px;"
                f"padding:14px 18px;margin:6px 0'><div style='color:#fff'>{label}</div>"
                f"<div style='color:{color};font-size:2rem;font-weight:700'>{risk:.0%} · {word}</div>"
                f"<div style='color:#9aa4af'>Would have won {sum(results)} of the last {n}</div></div>",
                unsafe_allow_html=True)
    return risk


def over_under(values, default, step, key):
    left, right = st.columns([1, 2])
    side = left.radio("Pick", ["Over", "Under"], horizontal=True, key=key + "side")
    top = float(max(values.max(), default) // step * step + step) + 0.5
    line = right.slider("Line", 0.5, top, float(default), float(step), key=key + "line")
    wins = values > line if side == "Over" else values < line
    return side, line, [bool(w) for w in wins]


def half(x, step):
    return max(0.5, round((x - 0.5) / step) * step + 0.5)


def nfl_bets(player, season, tab="t"):
    last = player.iloc[-1]
    choices = NFL.get(last["position"])
    if not choices or last["season"] != season:
        return
    st.markdown("### Build your bet")
    pid = str(last["player_id"])
    stat = st.selectbox("Bet type", choices, key=tab + pid + "stat")
    key = tab + pid + stat
    recent = player[(player["season_type"] == "REG") & (player["season"] >= season - 1)]
    if recent.empty:
        return
    info = health.check(recent, season)
    health.show(info)
    if info["status"] in ("Out", "Doubtful"):
        return st.info("No rating while he is unlikely to play.")
    rows = info["healthy"].tail(16)
    if rows.empty:
        return
    if stat in TD or stat.startswith("Longest"):
        longest, scored, first = plays(season)
    games = [(pid, int(r.season), int(r.week)) for r in rows.itertuples()]

    book = {}
    if stat in BOOK and odds.api_key() and st.toggle("Load sportsbook odds", key=key + "load"):
        try:
            book = odds.player_prices(last["team"], last["player_display_name"], BOOK[stat])
            if not book:
                st.caption("No sportsbook odds posted yet.")
        except Exception as error:
            st.caption(f"Odds are unavailable: {error}")

    if stat in TD:
        hits = [g in (scored if stat == "Anytime TD" else first) for g in games]
        risk = show(f"{stat}: yes", hits, info["status"])
        price = book.get("Yes", (None, None))[1]
    else:
        if stat.startswith("Longest"):
            values = pd.Series([longest.get((YARDS[stat], *g), 0) for g in games], dtype=float)
        elif stat == "Rush + rec yards":
            values = rows["rushing_yards"] + rows["receiving_yards"]
        else:
            values = rows[YARDS[stat]]
        step = 1 if stat in ("Passing TDs", "Receptions", "Interceptions thrown",
                             "Rushing attempts") else 5
        point = book.get("Over", book.get("Under", (None, None)))[0]
        side, line, wins = over_under(values.fillna(0), half(point or values.median(), step), step, key)
        risk = show(f"{side} {line:g} {stat.lower()}", wins, info["status"])
        price = book[side][1] if side in book and book[side][0] == line else None
    if risk is not None:
        compare(risk, key + str(price), price)


@st.cache_data(ttl=86400)
def fight_logs():
    events = ufc.load("ufc_event_details")
    events["DATE"] = pd.to_datetime(events["DATE"])
    fights = ufc.load("ufc_fight_results").merge(events[["EVENT", "DATE"]], on="EVENT")
    strikes, control = defaultdict(float), defaultdict(float)
    for r in ufc.load("ufc_fight_stats").to_dict("records"):
        strikes[(r["EVENT"], r["BOUT"], r["FIGHTER"])] += ufc.landed(r["SIG.STR."])
        control[(r["EVENT"], r["BOUT"], r["FIGHTER"])] += ufc.seconds(r["CTRL"]) / 60
    logs = defaultdict(list)
    for r in fights.sort_values("DATE").to_dict("records"):
        rounds = (int(r["ROUND"]) - 1) + ufc.seconds(r["TIME"]) / 300
        names = [n.strip() for n in r["BOUT"].split(" vs. ")]
        for name, result in zip(names, str(r["OUTCOME"]).split("/")):
            k = (r["EVENT"], r["BOUT"], name)
            logs[name].append((rounds, strikes.get(k, 0), control.get(k, 0), result, str(r["METHOD"])))
    return dict(logs)


def ufc_bets(a, b, p, tab):
    key = tab + a + b
    logs = fight_logs()
    st.markdown("### Build your bet")
    kind = st.selectbox("Bet type", ["Money line", "KO/TKO win", "Submission win", "Total rounds",
                                     "Significant strikes", "Control time (minutes)"], key=key + "kind")
    key += kind
    if kind == "Total rounds":
        side = st.radio("Pick", ["Over", "Under"], horizontal=True, key=key + "side")
        line = st.select_slider("Rounds", [0.5, 1.5, 2.5], 1.5, key=key + "rounds")
        past = logs.get(a, [])[-10:] + logs.get(b, [])[-10:]
        risk = show(f"{side} {line} rounds", [(f[0] > line) == (side == "Over") for f in past])
    else:
        pick = st.radio("Fighter", [a, b], horizontal=True, key=key + "pick")
        other = b if pick == a else a
        key += pick
        mine, theirs = logs.get(pick, [])[-10:], logs.get(other, [])[-10:]
        if kind == "Money line":
            chance = p if pick == a else 1 - p
            try:
                market = odds.fight_odds(a, b) if odds.api_key() else None
            except Exception:
                market = None
            if market:
                chance = (chance + market[0 if pick == a else 1]) / 2
            risk = 1 - chance
            color = GREEN if risk < 0.35 else WHITE if risk < 0.5 else RED
            st.markdown(f"<div style='color:{color};font-size:2rem;font-weight:700'>"
                        f"{risk:.0%} risk of losing</div>", unsafe_allow_html=True)
        elif kind.endswith("win"):
            word = "KO" if kind.startswith("KO") else "Submission"
            hits = [f[3] == "W" and word in f[4] for f in mine]
            hits += [f[3] == "L" and word in f[4] for f in theirs]  # opponent's losses that way
            risk = show(f"{pick} wins by {kind[:-4]}", hits)
        else:
            column = 1 if kind == "Significant strikes" else 2
            values = pd.Series([f[column] for f in mine], dtype=float)
            if values.empty:
                return st.info("No past fights to rate.")
            step = 5 if column == 1 else 1
            side, line, wins = over_under(values, half(values.median(), step), step, key)
            risk = show(f"{pick} {side.lower()} {line:g} {kind.lower()}", wins)
    if risk is not None:
        compare(risk, key)

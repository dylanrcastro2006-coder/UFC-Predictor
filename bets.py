"""Dark theme and over/under risk calculator."""
from collections import defaultdict

import pandas as pd
import streamlit as st

import odds
import ufc_predictor as ufc

GREEN, WHITE, RED = "#28d391", "#ffffff", "#ff5c5c"
NFL = {"QB": {"Passing yards": ["passing_yards"], "Passing TDs": ["passing_tds"],
              "Rushing yards": ["rushing_yards"]},
       "RB": {"Rushing yards": ["rushing_yards"], "Receiving yards": ["receiving_yards"],
              "Receptions": ["receptions"], "Rush + rec yards": ["rushing_yards", "receiving_yards"]},
       "WR": {"Receiving yards": ["receiving_yards"], "Receptions": ["receptions"]}}
NFL["TE"] = NFL["WR"]
BOOK = {"Passing yards": "player_pass_yds", "Passing TDs": "player_pass_tds",
        "Rushing yards": "player_rush_yds", "Receiving yards": "player_reception_yds",
        "Receptions": "player_receptions"}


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
</style><div class="brand">The Prediction Lab</div>""", unsafe_allow_html=True)


def show(label, results):
    """results: True/False for each past game where this bet would have won."""
    n = len(results)
    if n < 4:
        return st.info("Not enough past games to rate this bet.")
    # +1 and +2 stop small samples from showing 0% or 100% risk
    risk = (n - sum(results) + 1) / (n + 2)
    word, color = (("Low risk", GREEN) if risk < 0.30 else ("Moderate risk", WHITE)
                   if risk < 0.45 else ("High risk", RED) if risk < 0.60 else ("Very high risk", RED))
    st.markdown(f"<div style='background:#14181d;border:1px solid {color};border-radius:16px;"
                f"padding:14px 18px;margin:6px 0'><div style='color:#fff'>{label}</div>"
                f"<div style='color:{color};font-size:2rem;font-weight:700'>{risk:.0%} · {word}</div>"
                f"<div style='color:#9aa4af'>Would have won {sum(results)} of the last {n}</div></div>",
                unsafe_allow_html=True)


def over_under(values, default, step, key):
    left, right = st.columns([1, 2])
    side = left.radio("Pick", ["Over", "Under"], horizontal=True, key=key + "side")
    top = float(max(values.max(), default) // step * step + step) + 0.5
    line = right.slider("Line", 0.5, top, float(default), float(step), key=key + "line")
    wins = values > line if side == "Over" else values < line
    return side, line, [bool(w) for w in wins]


def half(x, step):
    return max(0.5, round((x - 0.5) / step) * step + 0.5)


def nfl_bets(player, season):
    last = player.iloc[-1]
    choices = NFL.get(last["position"])
    if not choices or last["season"] != season:
        return
    st.markdown("### Build your bet")
    pid = str(last["player_id"])
    stat = st.selectbox("Bet type", list(choices), key=pid + "stat")
    games = player[player["season_type"] == "REG"][choices[stat]].sum(axis=1).tail(16)
    if games.empty:
        return
    step = 1 if stat in ("Passing TDs", "Receptions") else 5
    default = half(games.median(), step)
    if stat in BOOK and odds.api_key() and st.toggle("Use sportsbook line", key=pid + "book"):
        try:
            found = odds.player_props(last["team"], last["player_display_name"], [BOOK[stat]])
            if found:
                default = half(found[BOOK[stat]], step)
                st.caption(f"Sportsbook line: {found[BOOK[stat]]:g}")
            else:
                st.caption("No sportsbook line posted yet.")
        except Exception as error:
            st.caption(f"Odds are unavailable: {error}")
    side, line, wins = over_under(games, default, step, pid + stat)
    show(f"{side} {line:g} {stat.lower()}", wins)


@st.cache_data(ttl=86400)
def fight_logs():
    events = ufc.load("ufc_event_details")
    events["DATE"] = pd.to_datetime(events["DATE"])
    fights = ufc.load("ufc_fight_results").merge(events[["EVENT", "DATE"]], on="EVENT")
    strikes = defaultdict(float)
    for r in ufc.load("ufc_fight_stats").to_dict("records"):
        strikes[(r["EVENT"], r["BOUT"], r["FIGHTER"])] += ufc.landed(r["SIG.STR."])
    logs = defaultdict(list)
    for r in fights.sort_values("DATE").to_dict("records"):
        rounds = (int(r["ROUND"]) - 1) + ufc.seconds(r["TIME"]) / 300
        for name in r["BOUT"].split(" vs. "):
            name = name.strip()
            logs[name].append((rounds, strikes.get((r["EVENT"], r["BOUT"], name), 0)))
    return dict(logs)


def ufc_bets(a, b, p, tab):
    key = tab + a + b
    logs = fight_logs()
    st.markdown("### Build your bet")
    kind = st.selectbox("Bet type", ["Winner", "Total rounds", "Significant strikes"], key=key + "kind")
    if kind == "Winner":
        pick = st.radio("Fighter", [a, b], horizontal=True, key=key + "win")
        chance = p if pick == a else 1 - p
        try:
            market = odds.fight_odds(a, b) if odds.api_key() else None
        except Exception:
            market = None
        if market:
            chance = (chance + market[0 if pick == a else 1]) / 2
        risk = 1 - chance
        color = GREEN if risk < 0.35 else WHITE if risk < 0.5 else RED
        word = "Low risk" if risk < 0.35 else "Moderate risk" if risk < 0.5 else "High risk"
        st.markdown(f"<div style='color:{color};font-size:2rem;font-weight:700'>"
                    f"{risk:.0%} · {word}</div>", unsafe_allow_html=True)
        st.caption("Chance this pick loses: " + ("model and betting odds averaged." if market
                                                 else "model only."))
    elif kind == "Total rounds":
        side = st.radio("Pick", ["Over", "Under"], horizontal=True, key=key + "side")
        line = st.select_slider("Rounds", [0.5, 1.5, 2.5], 1.5, key=key + "rounds")
        past = logs.get(a, [])[-10:] + logs.get(b, [])[-10:]
        show(f"{side} {line} rounds", [(r > line) == (side == "Over") for r, _ in past])
    else:
        pick = st.radio("Fighter", [a, b], horizontal=True, key=key + "str")
        values = pd.Series([s for _, s in logs.get(pick, [])[-10:]], dtype=float)
        if values.empty:
            return st.info("No past fights to rate.")
        side, line, wins = over_under(values, half(values.median(), 5), 5, key + pick)
        show(f"{pick} {side.lower()} {line:g} significant strikes", wins)

"""NBA Elo ratings, predictions and game odds."""
import json
import urllib.request
from statistics import NormalDist, mean, median

import pandas as pd
import streamlit as st

import bets
import odds

URL = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/scoreboard?dates={}-{}&limit=500"
HOME = 70  # home court, in Elo points


@st.cache_data(ttl=3600, show_spinner="Loading NBA games...")
def games():
    today = pd.Timestamp.today().normalize()
    year = today.year if today.month >= 10 else today.year - 1
    start, stop, out = pd.Timestamp(year - 1, 10, 1), today + pd.Timedelta(days=7), {}
    while start <= stop:  # one month per request
        end = min(start + pd.offsets.MonthEnd(0), stop)
        req = urllib.request.Request(URL.format(f"{start:%Y%m%d}", f"{end:%Y%m%d}"),
                                     headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as r:
            for e in json.load(r).get("events", []):
                if e.get("season", {}).get("type") == 1:  # skip preseason
                    continue
                sides = {c["homeAway"]: c for c in e["competitions"][0]["competitors"]}
                out[e["id"]] = dict(
                    date=e["date"], done=e["status"]["type"]["completed"],
                    state=e["status"]["type"]["state"],
                    home=sides["home"]["team"]["displayName"], away=sides["away"]["team"]["displayName"],
                    hs=float(sides["home"].get("score") or 0), as_=float(sides["away"].get("score") or 0))
        start = end + pd.Timedelta(days=1)
    return sorted(out.values(), key=lambda g: g["date"])


def ratings(all_games):
    elo, scored, allowed = {}, {}, {}
    for g in all_games:
        if not g["done"]:
            continue
        h, a = g["home"], g["away"]
        diff = elo.get(h, 1500) + HOME - elo.get(a, 1500)
        change = 20 * ((g["hs"] > g["as_"]) - 1 / (1 + 10 ** (-diff / 400)))
        elo[h], elo[a] = elo.get(h, 1500) + change, elo.get(a, 1500) - change
        for team, f, x in ((h, g["hs"], g["as_"]), (a, g["as_"], g["hs"])):
            scored.setdefault(team, []).append(f)
            allowed.setdefault(team, []).append(x)
    return elo, scored, allowed


def lines(home, away):
    for e in odds.get("basketball_nba/odds", regions="us", markets="h2h,spreads,totals",
                      oddsFormat="american"):
        if odds.key(e["home_team"])[-5:] == odds.key(home)[-5:] and \
           odds.key(e["away_team"])[-5:] == odds.key(away)[-5:]:
            found = {}
            for book in e["bookmakers"]:
                for m in book["markets"]:
                    for o in m["outcomes"]:
                        if m["key"] == "spreads" and o["name"] == e["home_team"]:
                            found.setdefault("spread", []).append(o["point"])
                        if m["key"] == "totals" and o["name"] == "Over":
                            found.setdefault("total", []).append(o["point"])
                        if m["key"] == "h2h":
                            found.setdefault("ml" + ("h" if o["name"] == e["home_team"] else "a"), []).append(o["price"])
            return {k: median(v) for k, v in found.items()}
    return {}


def render():
    all_games = games()
    elo, scored, allowed = ratings(all_games)
    coming = [g for g in all_games if g["state"] == "pre"]
    if coming:
        i = st.selectbox("Game", range(len(coming)), format_func=lambda i: (
            f"{coming[i]['away']} at {coming[i]['home']} "
            f"({pd.Timestamp(coming[i]['date']).tz_convert('America/Chicago'):%b %d})"))
        h, a = coming[i]["home"], coming[i]["away"]
        if h in elo and a in elo:
            diff = elo[h] + HOME - elo[a]
            p, margin = 1 / (1 + 10 ** (-diff / 400)), diff / 28
            total = sum(mean(x[t][-15:]) for x in (scored, allowed) for t in (h, a)) / 2
            x, y, z = st.columns(3)
            x.metric(f"{h} win chance", f"{p:.0%}", f"Elo {elo[h]:.0f} vs {elo[a]:.0f}", delta_color="off")
            y.metric("Predicted margin", f"{h if margin >= 0 else a} by {abs(margin):.1f}")
            z.metric("Predicted total", f"{total:.0f}")
            book = {}
            if odds.api_key() and st.toggle("Load sportsbook odds", key="nbaload"):
                try:
                    book = lines(h, a)
                    if not book:
                        st.caption("No odds posted for this game.")
                except Exception as error:
                    st.caption(f"Odds are unavailable: {error}")
            kind = st.radio("Bet", ["Money line", "Spread", "Total points"], horizontal=True)
            key = f"nba{h}{a}{kind}"
            price = None
            if kind == "Money line":
                team = st.radio("Team", [h, a], horizontal=True, key=key + "t")
                win = p if team == h else 1 - p
                ml = book.get("mlh" if team == h else "mla")
                price = int(ml) if ml else None
                key += team
            elif kind == "Spread":
                team = st.radio("Team", [h, a], horizontal=True, key=key + "t")
                base = book.get("spread", round(-margin * 2) / 2)
                line = st.number_input(f"{team} spread", value=float(base if team == h else -base),
                                       step=0.5, key=key + team)
                win = 1 - NormalDist(margin if team == h else -margin, 12).cdf(-line)
                key += team
            else:
                side = st.radio("Pick", ["Over", "Under"], horizontal=True, key=key + "s")
                line = st.number_input("Total", value=float(book.get("total", round(total) + 0.5)),
                                       step=0.5, key=key + "l")
                over = 1 - NormalDist(total, 18).cdf(line)
                win = over if side == "Over" else 1 - over
            color = bets.GREEN if win > 0.65 else bets.WHITE if win > 0.5 else bets.RED
            st.markdown(f"<div style='color:{color};font-size:2rem;font-weight:700'>"
                        f"{1 - win:.0%} risk of losing</div>", unsafe_allow_html=True)
            bets.compare(1 - win, key + str(price), price)
    else:
        st.info("No NBA games listed in the next week.")
    st.markdown("#### Elo rankings")
    st.dataframe(pd.DataFrame(sorted(elo.items(), key=lambda t: -t[1]), columns=["Team", "Elo"]).round(0),
                 hide_index=True)

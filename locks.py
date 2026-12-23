"""Locks of the Week: the highest-probability picks in the next 7 days."""
import pandas as pd
import streamlit as st

import bets
import nba
import odds
import tennis


def blend(model, market):
    return model if market is None else (model + market) / 2


def pick(name, game, model, market):
    """Turn a chance for side one into the favorite's pick."""
    chance = blend(model, market)
    flip = chance < 0.5
    return dict(team=name[1] if flip else name[0], game=game, chance=max(chance, 1 - chance),
                source="model only" if market is None else "model + betting odds")


def nfl_picks():
    g = pd.read_csv("https://github.com/nflverse/nflverse-data/releases/download/schedules/games.csv")
    g = g[g["season"] >= 2018].sort_values("gameday")
    elo, season = {}, None
    for r in g[g["home_score"].notna()].itertuples():
        if r.season != season:  # pull ratings toward average each new season
            elo, season = {t: 1500 + (v - 1500) * 2 / 3 for t, v in elo.items()}, r.season
        h, a = elo.get(r.home_team, 1500), elo.get(r.away_team, 1500)
        result = 1 if r.home_score > r.away_score else 0 if r.home_score < r.away_score else 0.5
        change = 20 * (result - 1 / (1 + 10 ** ((a - h - 48) / 400)))
        elo[r.home_team], elo[r.away_team] = h + change, a - change
    today = pd.Timestamp.now(tz="America/Chicago").tz_localize(None).normalize()
    days = pd.to_datetime(g["gameday"])
    out = []
    for r in g[g["home_score"].isna() & (days >= today) & (days <= today + pd.Timedelta(days=7))].itertuples():
        model = 1 / (1 + 10 ** ((elo.get(r.away_team, 1500) - elo.get(r.home_team, 1500) - 48) / 400))
        market = None
        if pd.notna(r.home_moneyline) and pd.notna(r.away_moneyline):
            h, a = bets.to_chance(r.home_moneyline), bets.to_chance(r.away_moneyline)
            market = h / (h + a)
        out.append(pick((r.home_team, r.away_team), f"{r.away_team} at {r.home_team}, {r.gameday}", model, market))
    return out


def nba_picks():
    games = nba.games()
    elo, scored, allowed = nba.ratings(games)
    now, out = pd.Timestamp.now(tz="UTC"), []
    for g in games:
        h, a = g["home"], g["away"]
        when = pd.Timestamp(g["date"])
        if g["state"] != "pre" or not now < when < now + pd.Timedelta(days=7) or h not in elo or a not in elo:
            continue
        model, market = nba.predict(g, elo, scored, allowed)[0], None
        if odds.api_key():
            try:
                book = nba.lines(h, a)
                if "mlh" in book and "mla" in book:
                    x, y = bets.to_chance(book["mlh"]), bets.to_chance(book["mla"])
                    market = x / (x + y)
            except Exception:
                pass
        out.append(pick((h, a), f"{a} at {h}, {when.tz_convert('America/Chicago'):%b %d}", model, market))
    return out


def tennis_picks():
    out = []
    for m in tennis.upcoming(7):
        book = tennis.players(m["tour"])
        a, b = book.get(odds.key(m["a"])), book.get(odds.key(m["b"]))
        if a and b and min(a["matches"], b["matches"]) >= 20:
            out.append(pick((m["a"], m["b"]), f"{m['event']}: {m['a']} vs. {m['b']}",
                            tennis.win_chance(a, b), m["market"]))
    return out


def render(ufc_picks):
    st.subheader("Safest picks, next 7 days")
    st.caption("These are the strongest favorites, not guarantees. Any of them can lose, "
               "and a likely winner can still be a bad price.")
    groups = {"UFC": ufc_picks, "NFL": nfl_picks, "NBA": nba_picks, "Tennis": tennis_picks}
    columns = st.columns(2)
    for i, (sport, source) in enumerate(groups.items()):
        with columns[i % 2].container(border=True):
            st.markdown(f"### {sport}")
            try:
                picks = sorted((p for p in source() if p["chance"] >= 0.65), key=lambda p: -p["chance"])[:5]
            except Exception as error:
                st.caption(f"Couldn't load: {error}")
                continue
            if not picks:
                st.caption("No pick reaches 65% this week.")
            for p in picks:
                st.markdown(f"<div style='border-left:4px solid {bets.GREEN};padding:4px 12px;margin:10px 0'>"
                            f"<b>{p['team']}</b> <span style='color:{bets.GREEN};font-size:1.4rem;float:right'>"
                            f"{p['chance']:.0%}</span><br><span style='color:#9aa4af'>{p['game']} · "
                            f"{p['source']}</span></div>", unsafe_allow_html=True)

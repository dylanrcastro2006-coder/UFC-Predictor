"""Safe Lays: NFL player prop parlays."""
from math import prod
from statistics import median, median_low

import pandas as pd
import streamlit as st

import health
import locks
import nfl
import odds


def player_logs():
    data = nfl.load()[0]
    data = data[(data["season"] >= nfl.season_now() - 1) & (data["season_type"] == "REG")]
    logs = {}
    for _, games in data.sort_values(["season", "week"]).groupby("player_id"):
        last = games.iloc[-1]
        if last["season"] == nfl.season_now():
            logs[(odds.key(last["player_display_name"]), last["team"])] = games
    return logs


def legs(events):
    """Every posted over and under, with its price and estimated chance."""
    logs, out = player_logs(), []
    for e in events:
        teams = [t for t, nick in odds.TEAMS.items()
                 if e["home_team"].endswith(nick) or e["away_team"].endswith(nick)]
        result = odds.get(f"americanfootball_nfl/events/{e['id']}/odds", regions="us",
                          markets=",".join(locks.PROPS), oddsFormat="american")
        posted = {}
        for book in result.get("bookmakers", []):
            for market in book["markets"]:
                for o in market["outcomes"]:
                    posted.setdefault((o["description"], market["key"], o["name"]), []).append(
                        (o["point"], o.get("price")))
        for (name, market, side), offers in posted.items():
            games = next((logs[(odds.key(name), t)] for t in teams if (odds.key(name), t) in logs), None)
            if games is None:
                continue
            info = health.check(games, nfl.season_now())
            games = info["healthy"].tail(10)
            if info["status"] in ("Out", "Doubtful") or len(games) < 6:
                continue
            line = median_low([point for point, _ in offers])
            prices = [price for point, price in offers if point == line and price]
            if not prices:
                continue
            # median in decimal odds, since American odds jump from -100 to +100
            decimal = median(1 + (p / 100 if p > 0 else 100 / -p) for p in prices)
            column, label = locks.PROPS[market]
            wins = games[column] > line if side == "Over" else games[column] < line
            chance = health.adjust((int(wins.sum()) + 1) / (len(games) + 2), info["status"])
            out.append(dict(
                player=name, stat=label, chance=chance, decimal=decimal,
                title=f"{name}: {side} {line:g} {label}",
                detail=f"{e['away_team']} at {e['home_team']} · odds {american(decimal)} · "
                       f"hit {int(wins.sum())} of last {len(games)}"
                       + (" · QUESTIONABLE" if info["status"] == "Questionable" else ""),
                game=e["id"]))
    return sorted(out, key=lambda x: -x["chance"])


def american(decimal):
    return f"+{(decimal - 1) * 100:.0f}" if decimal >= 2 else f"-{100 / (decimal - 1):.0f}"


def evaluate(picks):
    for p in picks:
        locks.card(p["title"], p["chance"], p["detail"])
    chance = prod(p["chance"] for p in picks)
    payout = prod(p["decimal"] for p in picks)
    a, b, c = st.columns(3)
    a.metric("Chance all hit", f"{chance:.0%}")
    b.metric("Approx. parlay odds", american(payout))
    c.metric("Needed to break even", f"{1 / payout:.0%}")
    st.caption(f"$10 would return about ${10 * payout:.2f} including the stake. "
               f"Estimated to lose {1 - chance:.0%} of the time.")
    if len({p["game"] for p in picks}) < len(picks):
        st.warning("Some picks share a game. They can rise or fall together, so this chance "
                   "may be off, and the sportsbook's same-game price will differ.")


def render():
    st.subheader("Safe Lays")
    st.caption("Every pick must hit, so each one you add lowers your chance. No lay is safe.")
    if not odds.api_key():
        return st.info("Add an odds API key to build lays.")
    now = pd.Timestamp.now(tz="UTC")
    events = sorted((e for e in odds.get("americanfootball_nfl/events")
                     if now < pd.Timestamp(e["commence_time"]) < now + pd.Timedelta(days=7)),
                    key=lambda e: e["commence_time"])
    if not events:
        return st.info("No NFL games listed in the next 7 days.")
    chosen = st.multiselect("Games for your lay (each uses up to 4 odds credits)", events,
                            key="laygames", max_selections=6,
                            format_func=lambda e: f"{e['away_team']} at {e['home_team']}")
    if not chosen:
        return st.info("Choose one or more games. More games give better options.")
    available = legs(chosen)
    size = st.slider("Picks in the lay", 3, 10, 3, key="laysize")
    ready, own = st.tabs(["Pre-made", "Build your own"])
    with ready:
        best, used = [], set()
        for leg in available:  # already sorted safest first
            if leg["chance"] >= 0.65 and leg["player"] not in used:
                best.append(leg)
                used.add(leg["player"])
        if len(best) < size:
            st.info(f"Only {len(best)} players reach 65%. Lower the number or add games.")
        else:
            evaluate(best[:size])
    with own:
        mine = st.multiselect(
            "Choose 3 to 10 picks", range(len(available)), max_selections=10, key="laymine",
            format_func=lambda i: f"{available[i]['title']} ({available[i]['chance']:.0%})")
        picks = [available[i] for i in mine]
        if len(picks) < 3:
            st.info("Add at least 3 picks.")
        elif len({(p["player"], p["stat"]) for p in picks}) < len(picks):
            st.error("Pick only one side of each player's stat.")
        else:
            evaluate(picks)

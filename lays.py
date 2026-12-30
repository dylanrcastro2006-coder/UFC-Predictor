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
    if len({p["game"] for p in picks}) < len(picks):
        st.warning("Some picks share a team or game. They can rise or fall together, so this "
                   "chance may be off, and same-game pricing will differ.")
    if not all(p["decimal"] for p in picks):
        st.metric("Chance all hit", f"{chance:.0%}")
        return st.caption("Enter odds for every pick to see the payout.")
    payout = prod(p["decimal"] for p in picks)
    a, b, c = st.columns(3)
    a.metric("Chance all hit", f"{chance:.0%}")
    b.metric("Approx. parlay odds", american(payout))
    c.metric("Needed to break even", f"{1 / payout:.0%}")
    st.caption(f"$10 would return about ${10 * payout:.2f} including the stake. "
               f"Estimated to lose {1 - chance:.0%} of the time.")
STATS = {"Passing yards": "passing_yards", "Passing TDs": "passing_tds",
         "Interceptions thrown": "passing_interceptions", "Rushing yards": "rushing_yards",
         "Rushing attempts": "carries", "Receptions": "receptions",
         "Receiving yards": "receiving_yards", "Anytime TD": None}


def builder(posted):
    """Choose player, stat, amount and side. posted: sportsbook legs, to prefill odds."""
    logs = player_logs()
    mine = st.session_state.setdefault("mylay", [])
    who = st.selectbox("Player", sorted(logs), index=None, key="lbwho",
                       format_func=lambda k: f"{logs[k].iloc[-1]['player_display_name']} ({k[1]})")
    if who:
        name = logs[who].iloc[-1]["player_display_name"]
        stat = st.selectbox("Stat", list(STATS), key="lbstat")
        info = health.check(logs[who], nfl.season_now())
        health.show(info)
        healthy = info["healthy"].tail(10)
        if STATS[stat] is None:  # anytime TD: any rushing or receiving score
            games = (healthy["rushing_tds"] + healthy["receiving_tds"]).fillna(0)
        else:
            games = healthy[STATS[stat]].fillna(0)
        if info["status"] in ("Out", "Doubtful") or len(games) < 4:
            st.info("This player can't be rated right now.")
        else:
            if STATS[stat] is None:
                side, line = "Yes", 0.5
                hits = int((games > 0).sum())
                title = f"{name}: anytime TD"
                price = None
                if odds.api_key() and st.toggle("Load sportsbook odds (uses credits)", key=f"lbtd{who}"):
                    try:
                        price = odds.player_prices(who[1], name, "player_anytime_td").get("Yes", (None, None))[1]
                    except Exception as error:
                        st.caption(f"Odds are unavailable: {error}")
                chance = health.adjust((hits + 1) / (len(games) + 2), info["status"])
                price = st.number_input("Sportsbook odds (optional, like -110 or 150)", value=price,
                                        step=5, key=f"lbodds{who}{title}{price}")
            else:
                left, right = st.columns(2)
                step = 1.0 if stat in ("Passing TDs", "Interceptions thrown", "Receptions",
                                       "Rushing attempts") else 5.0
                line = right.number_input("Amount (line)", min_value=0.5, step=step,
                                          value=float(int(games.median())) + 0.5,
                                          key=f"lbline{who}{stat}")
                side = left.radio("Pick", ["Over", "Under"], horizontal=True, key="lbside")
                hits = int((games > line).sum() if side == "Over" else (games < line).sum())
                chance = health.adjust((hits + 1) / (len(games) + 2), info["status"])
                title = f"{name}: {side} {line:g} {stat.lower()}"
                match = next((p for p in posted if p["title"].lower() == title.lower()), None)
                price = st.number_input(
                    "Sportsbook odds (optional, like -110 or 150)", step=5, key=f"lbodds{who}{title}",
                    value=int(american(match["decimal"])) if match else None)
            decimal = None
            if price is not None and abs(price) >= 100:
                decimal = 1 + (price / 100 if price > 0 else 100 / -price)
            locks.card(title, chance, f"hit {hits} of last {len(games)} healthy games")
            if st.button("Add to lay", key="lbadd"):
                others = [p for p in mine if (p["player"], p["stat"]) != (name, stat)]
                if len(others) >= 10:
                    st.warning("A lay can have at most 10 picks.")
                else:
                    detail = (f"{who[1]} · " + (f"odds {price:+d} · " if decimal else "")
                              + f"hit {hits} of last {len(games)}")
                    mine[:] = others + [dict(player=name, stat=stat, title=title, chance=chance,
                                             decimal=decimal, detail=detail, game=who[1])]
    st.markdown(f"### Your lay ({len(mine)} picks)")
    if not mine:
        return st.caption("Add at least 3 picks.")
    drop = st.selectbox("Remove a pick", range(len(mine)), index=None, key="lbdrop",
                        format_func=lambda i: mine[i]["title"])
    left, right = st.columns(2)
    if left.button("Remove", key="lbremove") and drop is not None:
        mine.pop(drop)
        st.rerun()
    if right.button("Clear all", key="lbclear"):
        mine.clear()
        st.rerun()
    if len(mine) < 3:
        for p in mine:
            locks.card(p["title"], p["chance"], p["detail"])
        st.info(f"Add {3 - len(mine)} more to rate the lay.")
    else:
        evaluate(mine)


def premade():
    """The safest posted props. Returns every posted leg."""
    if not odds.api_key():
        st.info("Add an odds API key for pre-made lays.")
        return []
    now = pd.Timestamp.now(tz="UTC")
    events = sorted((e for e in odds.get("americanfootball_nfl/events")
                     if now < pd.Timestamp(e["commence_time"]) < now + pd.Timedelta(days=7)),
                    key=lambda e: e["commence_time"])
    if not events:
        st.info("No NFL games listed in the next 7 days.")
        return []
    chosen = st.multiselect("Games for your lay (each uses up to 4 odds credits)", events,
                            key="laygames", max_selections=6,
                            format_func=lambda e: f"{e['away_team']} at {e['home_team']}")
    if not chosen:
        st.info("Choose one or more games. More games give better options.")
        return []
    available = legs(chosen)
    size = st.slider("Picks in the lay", 3, 10, 3, key="laysize")
    best, used = [], set()
    for leg in available:  # already sorted safest first
        if leg["chance"] >= 0.65 and leg["player"] not in used:
            best.append(leg)
            used.add(leg["player"])
    if len(best) < size:
        st.info(f"Only {len(best)} players reach 65%. Lower the number or add games.")
    else:
        evaluate(best[:size])
    return available


def render(ufc_fights):
    st.subheader("Safe Lays")
    st.caption("Every pick must hit, so each one you add lowers your chance. No lay is safe.")
    sport = st.radio("Sport", ["NFL", "NBA", "UFC", "Tennis"], horizontal=True, key="laysport")
    if sport != "NFL":
        import sportlays  # imported here because sportlays also uses this file
        return sportlays.render(sport, ufc_fights)
    ready, own = st.tabs(["Pre-made", "Build your own"])
    posted = []
    with ready:
        try:
            posted = premade()
        except Exception as error:
            st.info(f"Sportsbook lines are unavailable: {error}")
    with own:
        builder(posted)


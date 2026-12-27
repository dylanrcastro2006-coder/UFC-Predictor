"""Locks of the Week: the highest-probability picks in the next 7 days."""
import pandas as pd
import streamlit as st

import bets
import health
import nba
import nfl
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


PROPS = {"player_pass_yds": ("passing_yards", "passing yards"),
         "player_rush_yds": ("rushing_yards", "rushing yards"),
         "player_reception_yds": ("receiving_yards", "receiving yards"),
         "player_receptions": ("receptions", "receptions")}


def card(title, chance, detail):
    st.markdown(f"<div style='border-left:4px solid {bets.GREEN};padding:4px 12px;margin:10px 0'>"
                f"<b>{title}</b> <span style='color:{bets.GREEN};font-size:1.4rem;float:right'>"
                f"{chance:.0%}</span><br><span style='color:#9aa4af'>{detail}</span></div>",
                unsafe_allow_html=True)


def prop_picks(events):
    data = nfl.load()[0]
    data = data[data["season"] >= nfl.season_now() - 1]
    data = data[data["season_type"] == "REG"].sort_values(["season", "week"])
    logs = {}
    for _, games in data.groupby("player_id"):
        last = games.iloc[-1]
        if last["season"] == nfl.season_now():
            logs[(odds.key(last["player_display_name"]), last["team"])] = games
    out = []
    for e in events:
        teams = [t for t, nick in odds.TEAMS.items()
                 if e["home_team"].endswith(nick) or e["away_team"].endswith(nick)]
        result = odds.get(f"americanfootball_nfl/events/{e['id']}/odds", regions="us",
                          markets=",".join(PROPS), oddsFormat="american")
        lines = {}
        for book in result.get("bookmakers", []):
            for market in book["markets"]:
                for o in market["outcomes"]:
                    if o["name"] == "Over":
                        lines.setdefault((o["description"], market["key"]), []).append(o["point"])
        for (name, market), points in lines.items():
            games = next((logs[(odds.key(name), t)] for t in teams if (odds.key(name), t) in logs), None)
            if games is None:
                continue
            info = health.check(games, nfl.season_now())
            games = info["healthy"].tail(10)
            if info["status"] in ("Out", "Doubtful") or len(games) < 6:
                continue
            line = sorted(points)[len(points) // 2]
            column, label = PROPS[market]
            over, under = int((games[column] > line).sum()), int((games[column] < line).sum())
            side, hits = ("Over", over) if over >= under else ("Under", under)
            chance = (hits + 1) / (len(games) + 2)  # keeps small samples away from 100%
            chance = health.adjust(chance, info["status"])
            if chance >= 0.65:
                out.append((chance, f"{name}: {side} {line:g} {label}",
                            f"{e['away_team']} at {e['home_team']} · hit in {hits} of last {len(games)} healthy games · "
                            f"missed {info['missed']} this season"
                            + (" · QUESTIONABLE" if info["status"] == "Questionable" else "")))
    return sorted(out, reverse=True)[:10]


def props_section():
    st.markdown("### NFL player props")
    if not odds.api_key():
        return st.caption("Add an odds API key to see player prop picks.")
    try:
        now = pd.Timestamp.now(tz="UTC")
        events = sorted((e for e in odds.get("americanfootball_nfl/events")
                         if now < pd.Timestamp(e["commence_time"]) < now + pd.Timedelta(days=7)),
                        key=lambda e: e["commence_time"])
        if not events:
            return st.caption("No NFL games listed in the next 7 days.")
        chosen = st.multiselect("Games to scan (each uses up to 4 odds credits)", events, max_selections=6,
                                format_func=lambda e: f"{e['away_team']} at {e['home_team']}")
        if not chosen:
            return st.caption("Choose a game to see its strongest props.")
        picks = prop_picks(chosen)
        if not picks:
            return st.caption("No prop reaches 65%, or lines aren't posted yet.")
        for chance, title, detail in picks:
            card(title, chance, detail)
        st.caption("Based on recent games only. Out and Doubtful players are removed. Prices and matchups are not included.")
    except Exception as error:
        st.caption(f"Couldn't load player props: {error}")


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
    props_section()


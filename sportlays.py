"""Safe Lays for NBA, UFC and tennis."""
from statistics import NormalDist

import pandas as pd
import streamlit as st

import bets
import lays
import locks
import nba
import odds
import tennis


def leg(title, chance, game, detail, price=None):
    decimal = None
    if price and abs(price) >= 100:
        decimal = 1 + (price / 100 if price > 0 else 100 / -price)
        detail += f" · odds {int(price):+d}"
    return dict(title=title, chance=min(max(chance, 0.02), 0.98), game=game,
                detail=detail, decimal=decimal)


def nba_events():
    games = nba.games()
    elo, scored, allowed = nba.ratings(games)
    now, out = pd.Timestamp.now(tz="UTC"), []
    for g in games:
        h, a, when = g["home"], g["away"], pd.Timestamp(g["date"])
        if g["state"] != "pre" or not now < when < now + pd.Timedelta(days=7) or h not in elo or a not in elo:
            continue
        p, margin, total = nba.predict(g, elo, scored, allowed)
        try:
            book = nba.lines(h, a) if odds.api_key() else {}
        except Exception:
            book = {}
        label = f"{a} at {h}, {when.tz_convert('America/Chicago'):%b %d}"
        out.append(dict(label=label, h=h, a=a, p=p, margin=margin, total=total, book=book))
    return out


def nba_winners(events):
    out = []
    for e in events:
        for team, p, k in ((e["h"], e["p"], "mlh"), (e["a"], 1 - e["p"], "mla")):
            out.append(leg(f"{team} to win", p, e["label"], e["label"], e["book"].get(k)))
    return out


def nba_custom(e):
    kind = st.radio("Bet", ["Money line", "Spread", "Total points"], horizontal=True, key="slnbakind")
    if kind == "Total points":
        side = st.radio("Pick", ["Over", "Under"], horizontal=True, key="slnbaside")
        line = st.number_input("Total", value=float(e["book"].get("total", round(e["total"]) + 0.5)),
                               step=1.0, key="slnbatotal" + e["label"])
        over = 1 - NormalDist(e["total"], 18).cdf(line)
        return f"{side} {line:g} points", over if side == "Over" else 1 - over
    team = st.radio("Team", [e["h"], e["a"]], horizontal=True, key="slnbateam" + e["label"])
    home = team == e["h"]
    if kind == "Money line":
        return f"{team} to win", e["p"] if home else 1 - e["p"]
    base = e["book"].get("spread", round(-e["margin"] * 2) / 2)
    line = st.number_input(f"{team} spread", value=float(base if home else -base), step=0.5,
                           key="slnbaspread" + team)
    return f"{team} {line:+g}", 1 - NormalDist(e["margin"] if home else -e["margin"], 12).cdf(-line)


def ufc_winners(events):
    out = []
    for e in events:
        p = locks.blend(e["p"], e["market"])
        for name, chance in ((e["a"], p), (e["b"], 1 - p)):
            out.append(leg(f"{name} to win", chance, e["label"], e["label"]))
    return out


def ufc_custom(e):
    kind = st.selectbox("Bet", ["Winner", "KO/TKO win", "Submission win", "Total rounds"], key="slufckind")
    logs = bets.fight_logs()
    if kind == "Total rounds":
        side = st.radio("Pick", ["Over", "Under"], horizontal=True, key="slufcside")
        line = st.select_slider("Rounds", [0.5, 1.5, 2.5], 1.5, key="slufcline")
        past = logs.get(e["a"], [])[-10:] + logs.get(e["b"], [])[-10:]
        hits = sum((f[0] > line) == (side == "Over") for f in past)
        return f"{side} {line} rounds", (hits + 1) / (len(past) + 2)
    name = st.radio("Fighter", [e["a"], e["b"]], horizontal=True, key="slufcwho" + e["label"])
    if kind == "Winner":
        p = locks.blend(e["p"], e["market"])
        return f"{name} to win", p if name == e["a"] else 1 - p
    word = "KO" if kind.startswith("KO") else "Submission"
    other = e["b"] if name == e["a"] else e["a"]
    past = [f[3] == "W" and word in f[4] for f in logs.get(name, [])[-10:]]
    past += [f[3] == "L" and word in f[4] for f in logs.get(other, [])[-10:]]
    return f"{name} wins by {kind[:-4]}", (sum(past) + 1) / (len(past) + 2)


def tennis_events():
    out = []
    for m in tennis.upcoming(7):
        book = tennis.players(m["tour"])
        a, b = book.get(odds.key(m["a"])), book.get(odds.key(m["b"]))
        if a and b and min(a["matches"], b["matches"]) >= 20:
            out.append(dict(label=f"{m['event']}: {m['a']} vs. {m['b']}", a=m["a"], b=m["b"],
                            p=tennis.win_chance(a, b), market=m["market"]))
    return out


def tennis_custom(e):
    name = st.radio("Match winner", [e["a"], e["b"]], horizontal=True, key="sltenwho" + e["label"])
    p = locks.blend(e["p"], e["market"])
    return f"{name} to win", p if name == e["a"] else 1 - p


def tennis_manual():
    mine = st.session_state.setdefault("slTennis", [])
    tour = st.radio("Tour", ["atp", "wta"], format_func=str.upper, horizontal=True, key="sltour")
    book = tennis.players(tour)
    names = sorted(book, key=lambda k: book[k]["name"])
    show = lambda k: book[k]["name"]
    a = st.selectbox("Your pick to win", names, index=None, format_func=show, key="slta" + tour)
    b = st.selectbox("Opponent", names, index=None, format_func=show, key="sltb" + tour)
    if a and b and a != b:
        price = st.number_input("Sportsbook odds (optional)", value=None, step=5, key=f"sltp{a}{b}")
        game = " vs. ".join(sorted([show(a), show(b)]))
        new = leg(f"{show(a)} to win", tennis.win_chance(book[a], book[b]), game,
                  f"vs. {show(b)} · Elo only", price)
        locks.card(new["title"], new["chance"], new["detail"])
        if st.button("Add to lay", key="sltadd"):
            others = [x for x in mine if x["game"] != new["game"]]
            if len(others) < 10:
                mine[:] = others + [new]
    st.markdown(f"### Your lay ({len(mine)} picks)")
    if mine and st.button("Clear all", key="sltclear"):
        mine.clear()
        st.rerun()
    if len(mine) < 3:
        for x in mine:
            locks.card(x["title"], x["chance"], x["detail"])
        st.info("Add at least 3 picks.")
    else:
        lays.evaluate(mine)


def render(sport, ufc_fights):
    events_for, winners, custom = {
        "NBA": (nba_events, nba_winners, nba_custom),
        "UFC": (ufc_fights, ufc_winners, ufc_custom),
        "Tennis": (tennis_events, ufc_winners, tennis_custom)}[sport]
    events = events_for()
    if sport == "Tennis" and not events:
        st.info("No major matches have odds posted in the next 7 days. "
                "You can still build a lay from any matchups you choose.")
        return tennis_manual()
    if not events:
        return st.info(f"No upcoming {sport} events to build from right now."
                       + (" Tennis needs your odds key and posted matches." if sport == "Tennis" else ""))
    ready, own = st.tabs(["Pre-made", "Build your own"])
    with ready:
        size = st.slider("Picks in the lay", 3, 10, 3, key="slsize" + sport)
        best, used = [], set()
        for x in sorted(winners(events), key=lambda x: -x["chance"]):
            if x["chance"] >= 0.65 and x["game"] not in used:
                best.append(x)
                used.add(x["game"])
        if len(best) < size:
            st.info(f"Only {len(best)} picks reach 65% right now.")
            for x in best:
                locks.card(x["title"], x["chance"], x["detail"])
        else:
            lays.evaluate(best[:size])
    with own:
        mine = st.session_state.setdefault("sl" + sport, [])
        e = st.selectbox("Search for a game, fight or match", events, format_func=lambda e: e["label"],
                         key="slevent" + sport)
        title, chance = custom(e)
        price = st.number_input("Sportsbook odds (optional, like -110 or 150)", value=None, step=5,
                                key=f"slprice{sport}{e['label']}{title}")
        new = leg(title, chance, e["label"], e["label"], price)
        locks.card(new["title"], new["chance"], new["detail"])
        if st.button("Add to lay", key="sladd" + sport):
            # one pick per event, so picks don't depend on each other
            others = [x for x in mine if x["game"] != new["game"]]
            if len(others) >= 10:
                st.warning("A lay can have at most 10 picks.")
            else:
                mine[:] = others + [new]
        st.markdown(f"### Your lay ({len(mine)} picks)")
        if mine and st.button("Clear all", key="slclear" + sport):
            mine.clear()
            st.rerun()
        if len(mine) < 3:
            for x in mine:
                locks.card(x["title"], x["chance"], x["detail"])
            st.info("Add picks from at least 3 different events.")
        else:
            lays.evaluate(mine)


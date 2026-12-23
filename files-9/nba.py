"""NBA Elo ratings, predictions and game odds."""
from statistics import NormalDist, mean, median

import altair as alt
import pandas as pd
import streamlit as st

import bets
import odds

URL = ("https://raw.githubusercontent.com/sportsdataverse/hoopR-nba-data/"
       "main/nba/schedules/parquet/nba_schedule_{}.parquet")
HOME = 70  # home court, in Elo points


@st.cache_data(ttl=3600, show_spinner="Loading NBA games...")
def games():
    today = pd.Timestamp.today()
    season = today.year + 1 if today.month >= 10 else today.year  # named for its end year
    frames = [pd.read_parquet(URL.format(y)) for y in (season - 1, season)]
    d = pd.concat(frames).query("season_type != 1").sort_values("date")
    return [dict(date=r.date, done=bool(r.status_type_completed), state=r.status_type_state,
                 home=r.home_display_name, away=r.away_display_name,
                 hs=float(r.home_score), as_=float(r.away_score)) for r in d.itertuples()]


def predict(g, elo, scored, allowed):
    h, a = g["home"], g["away"]
    diff = elo[h] + HOME - elo[a]
    total = sum(mean(x[t][-15:]) for x in (scored, allowed) for t in (h, a)) / 2
    return 1 / (1 + 10 ** (-diff / 400)), diff / 28, total


def donut(home, away, p):
    d = pd.DataFrame({"Team": [home, away], "Chance": [p, 1 - p]})
    base = alt.Chart(d)
    ring = base.mark_arc(innerRadius=58, outerRadius=85, cornerRadius=5, padAngle=0.03).encode(
        theta="Chance:Q",
        color=alt.Color("Team:N", scale=alt.Scale(domain=[home, away], range=[bets.GREEN, bets.RED]),
                        legend=alt.Legend(orient="bottom", title=None, labelColor="#fff")),
        tooltip=["Team", alt.Tooltip("Chance:Q", format=".0%")])
    middle = alt.Chart(pd.DataFrame({"t": [f"{max(p, 1 - p):.0%}"]})).mark_text(
        fontSize=30, fontWeight="bold", color="#fff").encode(text="t:N")
    return (ring + middle).properties(height=230, background="transparent").configure_view(strokeWidth=0)


def cards(coming, elo, scored, allowed):
    """One card per matchup: model chart plus sportsbook odds."""
    columns = st.columns(2)
    shown = 0
    for g in coming:
        h, a = g["home"], g["away"]
        if h not in elo or a not in elo:
            continue
        p, margin, total = predict(g, elo, scored, allowed)
        book, note = {}, "No odds posted yet"
        if not odds.api_key():
            note = "Add an odds API key to see sportsbook odds"
        else:
            try:
                book = lines(h, a)
            except Exception as error:
                note = f"Odds are unavailable: {error}"
        with columns[shown % 2].container(border=True):
            when = pd.Timestamp(g["date"]).tz_convert("America/Chicago")
            st.markdown(f"#### {a} at {h}")
            st.caption(f"{when:%a, %b %d · %I:%M %p} Central · Model win chance")
            st.altair_chart(donut(h, a, p), theme=None)
            favorite = h if margin >= 0 else a
            st.markdown(f"**Model:** {favorite} by {abs(margin):.1f} · total {total:.0f}")
            if book:
                money = lambda k: f"{book[k]:+.0f}" if k in book else "n/a"
                st.markdown(f"**Money line:** {a} {money('mla')} · {h} {money('mlh')}")
                st.markdown(f"**Spread:** {h} {book.get('spread', 'n/a')} · "
                            f"**Over/under:** {book.get('total', 'n/a')}")
                if "mlh" in book and "mla" in book:
                    mh, ma = bets.to_chance(book["mlh"]), bets.to_chance(book["mla"])
                    st.caption(f"Market win chance: {h} {mh / (mh + ma):.0%}, {a} {ma / (mh + ma):.0%}")
            else:
                st.caption(note)
        shown += 1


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
    now = pd.Timestamp.now(tz="UTC")
    coming = [g for g in all_games if g["state"] == "pre"
              and now - pd.Timedelta(hours=3) < pd.Timestamp(g["date"]) < now + pd.Timedelta(days=3)]
    if coming:
        cards(coming, elo, scored, allowed)
        st.markdown("### Build your bet")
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
            try:
                book = lines(h, a) if odds.api_key() else {}
            except Exception:
                book = {}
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
        st.info("No NBA games listed in the next 3 days.")
    st.markdown("#### Elo rankings")
    st.dataframe(pd.DataFrame(sorted(elo.items(), key=lambda t: -t[1]), columns=["Team", "Elo"]).round(0),
                 hide_index=True)

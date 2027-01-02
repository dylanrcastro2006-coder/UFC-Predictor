"""Tennis Elo, upcoming matches and bet ratings.
Match data: TennisMyLife (free for personal, non-commercial use only).
Upcoming matches and prices: the-odds-api.com."""
import io
import urllib.error
import urllib.request
from statistics import median

import pandas as pd
import streamlit as st

import odds

DATA = "https://stats.tennismylife.org/data/{}"


# Grand Slams, tour finals, Masters 1000 and WTA 1000 (matched against odds-feed keys)
MAJOR = ("aus_open", "french_open", "wimbledon", "us_open", "finals", "indian_wells", "miami",
         "monte_carlo", "madrid", "italian", "canadian", "cincinnati", "china_open", "shanghai",
         "wuhan", "paris_masters", "qatar", "dubai")


@st.cache_data(ttl=21600, show_spinner="Loading tennis results...")
def matches(tour):
    suffix = "" if tour == "atp" else "_wta"
    year, frames = pd.Timestamp.today().year, []
    columns = ["tourney_name", "surface", "tourney_date", "match_num", "score", "round",
               "winner_name", "winner_age", "loser_name", "loser_age",
               "w_ace", "l_ace", "w_df", "l_df"]
    for y in range(year - 3, year + 1):
        req = urllib.request.Request(DATA.format(f"{y}{suffix}.csv"),
                                     headers={"User-Agent": "Mozilla/5.0"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                frames.append(pd.read_csv(io.BytesIO(r.read()), usecols=lambda c: c in columns))
        except urllib.error.HTTPError as error:
            if error.code != 404:  # a new season's file may not exist yet
                raise
    if not frames:
        raise ValueError("no tennis results files found")
    data = pd.concat(frames).reindex(columns=columns)
    return data.sort_values(["tourney_date", "match_num"])


@st.cache_data(ttl=21600)
def players(tour):
    book = {}
    for m in matches(tour).itertuples():
        date = pd.to_datetime(str(int(m.tourney_date)), format="%Y%m%d")
        w, l = (book.setdefault(odds.key(n), dict(name=n, elo=1500.0, matches=0, wins=0,
                                                  age=None, seen=date))
                for n in (m.winner_name, m.loser_name))
        expected = 1 / (1 + 10 ** ((l["elo"] - w["elo"]) / 400))
        for p, sign, years in ((w, 1, m.winner_age), (l, -1, m.loser_age)):
            k = 250 / (p["matches"] + 5) ** 0.4  # new players move faster
            p["elo"] += sign * k * (1 - expected)
            p["matches"] += 1
            p["wins"] += sign == 1
            p["seen"] = date
            if pd.notna(years):
                p["age"] = (years, date)
    return book


def profile(tour, k):
    """Stats page for one player, used by the search bar."""
    p, data = players(tour)[k], matches(tour)
    won = data["winner_name"].map(odds.key) == k
    mine = data[won | (data["loser_name"].map(odds.key) == k)].copy()
    mine["won"] = won[mine.index] if mine.index.is_unique else mine["winner_name"].map(odds.key) == k
    st.subheader(f"{p['name']} ({tour.upper()})")
    a, b, c, d = st.columns(4)
    a.metric("Elo", f"{p['elo']:.0f}")
    b.metric("Record", f"{p['wins']}-{p['matches'] - p['wins']}")
    c.metric("Win rate", f"{p['wins'] / p['matches']:.0%}")
    d.metric("Age", age(p))
    rows = {}
    for label, part in [("All surfaces", mine)] + [(x, mine[mine["surface"] == x])
                                                   for x in ("Hard", "Clay", "Grass")]:
        if part.empty:
            continue
        aces = part["w_ace"].where(part["won"], part["l_ace"]).mean()
        faults = part["w_df"].where(part["won"], part["l_df"]).mean()
        rows[label] = {"Matches": str(len(part)), "Win rate": f"{part['won'].mean():.0%}",
                       "Aces per match": "n/a" if pd.isna(aces) else f"{aces:.1f}",
                       "Double faults per match": "n/a" if pd.isna(faults) else f"{faults:.1f}"}
    st.table(pd.DataFrame(rows))
    recent = mine.tail(10).iloc[::-1]
    st.markdown("**Last 10 matches**")
    st.dataframe(pd.DataFrame({
        "Tournament": recent["tourney_name"], "Surface": recent["surface"], "Round": recent["round"],
        "Result": recent["won"].map({True: "Win", False: "Loss"}),
        "Opponent": recent["loser_name"].where(recent["won"], recent["winner_name"]),
        "Score": recent["score"]}), hide_index=True)
    st.caption("Last four seasons. Source: TennisMyLife, personal non-commercial use.")


def age(p):
    if not p["age"]:
        return "?"
    years, date = p["age"]
    return f"{years + (pd.Timestamp.today() - date).days / 365.25:.0f}"


def win_chance(a, b):
    return 1 / (1 + 10 ** ((b["elo"] - a["elo"]) / 400))


@st.cache_data(ttl=21600, show_spinner="Getting tennis matches...")
def upcoming(days=14):
    """Matches that sportsbooks have posted, with their win chance for player one."""
    if not odds.api_key():
        return []
    found, limit = [], pd.Timestamp.now(tz="UTC") + pd.Timedelta(days=days)
    for sport in odds.get("", all="false"):  # listing sports costs no credits
        if not sport["key"].startswith("tennis_") or not any(m in sport["key"] for m in MAJOR):
            continue
        for e in odds.get(f"{sport['key']}/odds", regions="us", markets="h2h", oddsFormat="decimal"):
            if pd.Timestamp(e["commence_time"]) > limit:
                continue
            a, b, chances = e["home_team"], e["away_team"], []
            for book in e["bookmakers"]:
                price = {o["name"]: o["price"] for o in book["markets"][0]["outcomes"]}
                if a in price and b in price:
                    chances.append((1 / price[a]) / (1 / price[a] + 1 / price[b]))
            found.append(dict(a=a, b=b, when=e["commence_time"], event=sport["title"],
                              tour="wta" if "_wta" in sport["key"] else "atp",
                              market=median(chances) if chances else None))
    return sorted(found, key=lambda m: m["when"])


def rating(chance, market, experienced):
    if not experienced:
        return "Stay away", "not enough match history"
    if market is not None and market - chance > 0.10:
        return "Stay away", "the price is much higher than Elo supports"
    if chance >= 0.70:
        return "Safer", "strong favorite"
    return ("Risky", "moderate edge") if chance >= 0.57 else ("Stay away", "close to a coin flip")


def matchup(a, b, market=None):
    p = win_chance(a, b)
    st.table(pd.DataFrame({x["name"]: {"Elo": f"{x['elo']:.0f}", "Matches (last 4 seasons)": str(x["matches"]),
                                       "Wins": str(x["wins"]), "Age": age(x)} for x in (a, b)}))
    fav, chance = (a, p) if p >= 0.5 else (b, 1 - p)
    fav_market = None if market is None else (market if fav is a else 1 - market)
    st.markdown(f"**Expected winner: {fav['name']}** ({chance:.0%} by Elo"
                + (f", {fav_market:.0%} by betting odds)" if market is not None else ")"))
    label, why = rating(chance, fav_market, min(a["matches"], b["matches"]) >= 20)
    odds.pill(label, why)


def render():
    st.caption("Grand Slams, tour finals and 1000-level events. "
               "Match data from TennisMyLife, for personal non-commercial use.")
    try:
        matches = upcoming()
    except Exception as error:
        matches = []
        st.warning(f"Couldn't get upcoming matches: {error}")
    if not matches:
        st.info("No major-event matches have odds posted in the next 14 days. "
                "Australian Open: qualifying starts Jan 11, main draw Jan 17-31, 2027.")
    for m in matches[:25]:
        when = pd.Timestamp(m["when"]).tz_convert("America/Chicago")
        with st.expander(f"{m['a']} vs. {m['b']} · {m['event']} · {when:%b %d}"):
            book = players(m["tour"])
            a, b = book.get(odds.key(m["a"])), book.get(odds.key(m["b"]))
            if a and b:
                matchup(a, b, m["market"])
            else:
                st.caption("No match history for one of these players.")
    st.markdown("### Compare any two players")
    book = players(st.radio("Tour", ["atp", "wta"], format_func=str.upper, horizontal=True))
    names = sorted(book, key=lambda k: book[k]["name"])
    a = st.selectbox("Player one", names, index=None, format_func=lambda k: book[k]["name"])
    b = st.selectbox("Player two", names, index=None, format_func=lambda k: book[k]["name"])
    if a and b and a != b:
        matchup(book[a], book[b])

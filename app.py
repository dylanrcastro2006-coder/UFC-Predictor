import json
import re
import unicodedata
import urllib.request
from collections import defaultdict
from datetime import timedelta

import pandas as pd
import streamlit as st
from PIL import Image, ImageDraw
import bets
import lays
import locks
import nba
import nfl
import odds
import tennis
import ufc_predictor as ufc

# Unofficial ESPN feed: free, no key, but it could change without notice
SCHEDULE = "https://site.api.espn.com/apis/site/v2/sports/mma/ufc/scoreboard?dates={}-{}"


def key(name):  # match spellings: accents, dots, hyphens, capitals
    plain = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z]", "", plain.lower())


@st.cache_resource(ttl=86400, show_spinner="Loading fights and training the model...")
def load():
    X, y, dates, state, bio = ufc.build()
    extra = defaultdict(lambda: dict(sub_att=0.0, leg=0.0, sub_wins=0))
    for r in ufc.load("ufc_fight_stats").to_dict("records"):
        if pd.notna(r["FIGHTER"]):
            e = extra[r["FIGHTER"]]
            e["sub_att"] += float(r["SUB.ATT"]) if pd.notna(r["SUB.ATT"]) else 0
            e["leg"] += ufc.landed(r["LEG"])
    for r in ufc.load("ufc_fight_results").to_dict("records"):
        names = [n.strip() for n in r["BOUT"].split(" vs. ")]
        if "Submission" in str(r["METHOD"]) and r["OUTCOME"] in ("W/L", "L/W"):
            extra[names[0 if r["OUTCOME"] == "W/L" else 1]]["sub_wins"] += 1
    lookup = {key(n): n for n in state}
    return ufc.train(X, y), state, bio, dates.max(), dict(extra), lookup


@st.cache_data(ttl=3600, show_spinner="Getting the schedule...")
def schedule():
    today = pd.Timestamp.now(tz="America/Chicago")
    url = SCHEDULE.format(f"{today:%Y%m%d}", f"{today + timedelta(days=60):%Y%m%d}")
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(request, timeout=20) as response:
        return json.load(response).get("events", [])


@st.cache_data(ttl=86400)
def history():
    events = ufc.load("ufc_event_details")
    events["DATE"] = pd.to_datetime(events["DATE"])
    fights = ufc.load("ufc_fight_results").merge(events[["EVENT", "DATE"]], on="EVENT")
    past = defaultdict(list)
    for r in fights.sort_values("DATE", ascending=False).to_dict("records"):
        names = [n.strip() for n in r["BOUT"].split(" vs. ")]
        if len(names) != 2:
            continue
        for name, opponent, result in zip(names, names[::-1], str(r["OUTCOME"]).split("/")):
            past[name].append({
                "Date": f"{r['DATE']:%b %Y}",
                "Result": {"W": "Win", "L": "Loss", "D": "Draw"}.get(result, "No contest"),
                "Opponent": opponent, "Method": r["METHOD"], "Round": str(r["ROUND"])})
    return dict(past)


@st.cache_data(ttl=86400)
def weights():  # weight class of each fighter's most recent bout
    events = ufc.load("ufc_event_details")
    events["DATE"] = pd.to_datetime(events["DATE"])
    fights = ufc.load("ufc_fight_results").merge(events[["EVENT", "DATE"]], on="EVENT")
    found = {}
    for r in fights.sort_values("DATE").to_dict("records"):
        match = re.search(r"(Women's )?(Strawweight|Flyweight|Bantamweight|Featherweight|"
                          r"Lightweight|Welterweight|Middleweight|Light Heavyweight|"
                          r"Heavyweight|Catch ?Weight)", str(r["WEIGHTCLASS"]))
        if match:
            for n in r["BOUT"].split(" vs. "):
                found[n.strip()] = match.group(0)
    return found


def style(s, e):
    """A rough guess from UFC numbers, not a record of the fighter's training."""
    if s["fights"] < 3 or s["secs"] == 0:
        return "Not enough data"
    mins = s["secs"] / 60
    tags = []
    if s["td"] / mins * 15 >= 2 and s["ctrl"] / s["secs"] >= 0.25:
        tags.append("Wrestler")
    if e["sub_att"] / mins * 15 >= 1 or e["sub_wins"] / s["fights"] >= 0.3:
        tags.append("BJJ / submissions")
    if s["sig"] and e["leg"] / s["sig"] >= 0.18:
        tags.append("Kickboxer")
    elif s["sig"] / mins >= 4 or s["kd"] / mins * 15 >= 0.6:
        tags.append("Striker / boxer")
    return ", ".join(tags) or "All-rounder"


def profile(name):
    s = state[name]
    e = extra.get(name, dict(sub_att=0, leg=0, sub_wins=0))
    n = max(s["fights"], 1)
    ctrl = int(s["ctrl"] / n)
    return {
        "Weight class": weights().get(name, "Unknown"),
        "Elo": f"{s['elo']:.0f}",
        "UFC fights": str(s["fights"]),
        "Sig. strikes per minute": f"{s['sig'] / max(s['secs'] / 60, 1):.1f}",
        "Sig. strikes per fight": f"{s['sig'] / n:.0f}",
        "Control time per fight": f"{ctrl // 60}:{ctrl % 60:02d}",
        "Style (estimate)": style(s, e),
    }


def rate(a, b, p):
    if not odds.api_key():
        return st.caption("Add an odds API key to see bet ratings.")
    try:
        market = odds.fight_odds(a, b)
    except Exception as error:
        return st.caption(f"Odds are unavailable: {error}")
    if not market:
        return st.caption("No odds posted for this matchup.")
    experienced = min(state[a]["fights"], state[b]["fights"]) >= 3
    for name, model_p, market_p in zip((a, b), (p, 1 - p), market):
        label, why = odds.rate_fighter(model_p, market_p, experienced)
        odds.pill(label, f"**{name}**: odds {market_p:.0%}, model {model_p:.0%}; {why}")


def show_fight(a, b, tab="u"):
    """a and b are names from the stats data, or None for a newcomer."""
    if a and b:
        today = pd.Timestamp.today()
        x = ufc.diff(ufc.snapshot(a, state[a], bio, today),
                     ufc.snapshot(b, state[b], bio, today))
        p = model.predict_proba([x])[0, 1]
        left, right = st.columns(2)
        left.metric(a, f"{p:.0%}")
        right.metric(b, f"{1 - p:.0%}")
        if round(p * 100) == 50:
            st.markdown("**Prediction: toss-up**")
        else:
            st.markdown(f"**Predicted winner: {a if p > 0.5 else b}**")
        rate(a, b, p)
        bets.ufc_bets(a, b, p, tab)
    else:
        st.caption("No prediction: a fighter has no UFC history in the data.")
        for n in (a, b):
            if n:
                odds.pill("Stay away", f"{n}: opponent has no UFC data")
    cols = {n: profile(n) for n in (a, b) if n}
    if cols:
        st.table(pd.DataFrame(cols))
    for name in cols:
        st.markdown(f"**{name}: past UFC fights**")
        st.dataframe(pd.DataFrame(history().get(name, [])), hide_index=True)


def lock_icon():  # green padlock drawn in code, so no image file is needed
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.arc((17, 5, 47, 41), 180, 360, fill="#28d391", width=7)
    draw.rectangle((17, 22, 23, 32), fill="#28d391")
    draw.rectangle((41, 22, 47, 32), fill="#28d391")
    draw.rounded_rectangle((10, 29, 54, 60), radius=7, fill="#28d391")
    draw.ellipse((28, 37, 36, 45), fill="#0b0d10")
    draw.rectangle((30, 43, 34, 52), fill="#0b0d10")
    return image


st.set_page_config(page_title="The Prediction Lab", page_icon=lock_icon(), layout="wide")
bets.theme()
brand, search_box = st.columns([1, 2], vertical_alignment="center")
brand.markdown("<div class='brand'>The Prediction Lab</div>", unsafe_allow_html=True)
model, state, bio, latest, extra, lookup = load()
st.caption(f"Fight data through {latest:%b %d, %Y}. Estimates only, not betting advice.")
try:
    data = nfl.load()[0].drop_duplicates("player_id", keep="last").dropna(subset=["player_display_name"])
    people = {f"{r.player_display_name} · NFL {r.position} {r.team}": r.player_id for r in data.itertuples()}
except Exception:
    people = {}
netters = {}
for tour in ("atp", "wta"):
    try:
        netters.update({f"{p['name']} · Tennis {tour.upper()}": (tour, k)
                        for k, p in tennis.players(tour).items()})
    except Exception:
        pass
found = search_box.selectbox("Search", [f"{n} · UFC" for n in sorted(state)] + sorted(people) + sorted(netters),
                             index=None, placeholder="Search fighters, NFL and tennis players",
                             label_visibility="collapsed")
def ufc_fights():  # upcoming fights for Safe Lays
    now, out = pd.Timestamp.now(tz="UTC"), []
    for event in schedule():
        if not now < pd.Timestamp(event["date"]) < now + timedelta(days=45):
            continue
        for fight in event["competitions"]:
            a, b = (lookup.get(key(c["athlete"]["displayName"])) for c in fight["competitors"])
            if not (a and b) or min(state[a]["fights"], state[b]["fights"]) < 3:
                continue
            x = ufc.diff(ufc.snapshot(a, state[a], bio, pd.Timestamp.today()),
                         ufc.snapshot(b, state[b], bio, pd.Timestamp.today()))
            try:
                market = (odds.fight_odds(a, b) or [None])[0] if odds.api_key() else None
            except Exception:
                market = None
            out.append(dict(a=a, b=b, market=market, label=f"{event['name']}: {a} vs. {b}",
                            p=model.predict_proba([x])[0, 1]))
    return out


def ufc_picks():
    now, out = pd.Timestamp.now(tz="UTC"), []
    for event in schedule():
        if not now < pd.Timestamp(event["date"]) < now + timedelta(days=7):
            continue
        for fight in event["competitions"]:
            a, b = (lookup.get(key(c["athlete"]["displayName"])) for c in fight["competitors"])
            if not (a and b) or min(state[a]["fights"], state[b]["fights"]) < 3:
                continue
            x = ufc.diff(ufc.snapshot(a, state[a], bio, pd.Timestamp.today()),
                         ufc.snapshot(b, state[b], bio, pd.Timestamp.today()))
            market = None
            if odds.api_key():
                try:
                    market = (odds.fight_odds(a, b) or [None])[0]
                except Exception:
                    pass
            out.append(locks.pick((a, b), f"{event['name']}: {a} vs. {b}",
                                  model.predict_proba([x])[0, 1], market))
    return out


best, parlays, upcoming, compare, fighters, players, hoops, courts = st.tabs(
    ["Locks of the Week", "Safe Lays", "Upcoming fights", "Compare any two", "Fighter stats",
     "NFL players", "NBA", "Tennis"])
with best:
    locks.render(ufc_picks)

if found:
    with st.container(border=True):
        if found in netters:
            tennis.profile(*netters[found])
        elif found in people:
            nfl.render(people[found], "s")
        else:
            st.table(pd.DataFrame({found[:-6]: profile(found[:-6])}))
            st.dataframe(pd.DataFrame(history().get(found[:-6], [])), hide_index=True)

with upcoming:
    try:
        events = [ev for ev in schedule()
                  if any(c["status"]["type"]["state"] == "pre" for c in ev["competitions"])]
        if not events:
            st.info("No upcoming events listed in the next 60 days.")
        else:
            event = st.selectbox("Event", events, format_func=lambda ev: ev["name"])
            when = pd.Timestamp(event["date"]).tz_convert("America/Chicago")
            st.caption(f"{when:%A, %B %d}")
            for fight in reversed(event["competitions"]):  # main event first
                if fight["status"]["type"]["state"] != "pre":
                    continue
                names = [c["athlete"]["displayName"] for c in fight["competitors"]]
                weight = fight.get("type", {}).get("abbreviation", "")
                with st.expander(f"{names[0]} vs. {names[1]}  {weight}"):
                    show_fight(*(lookup.get(key(n)) for n in names))
    except Exception as error:
        st.error(f"Couldn't read the schedule: {error}")

with compare:
    names = sorted(state)
    a = st.selectbox("Fighter one", names, index=None)
    b = st.selectbox("Fighter two", names, index=None)
    if a and b and a != b:
        show_fight(a, b, "c")

with fighters:
    name = st.selectbox("Search for a fighter", sorted(state), index=None)
    if name:
        record = pd.DataFrame(history().get(name, []))
        if not record.empty:
            count = record["Result"].value_counts()
            st.subheader(f"UFC record: {count.get('Win', 0)}-{count.get('Loss', 0)}-{count.get('Draw', 0)}")
        b = bio.get(name, {})
        if pd.notna(b.get("dob")):
            st.write(f"Age: {(pd.Timestamp.today() - b['dob']).days // 365}")
        if pd.notna(b.get("reach")):
            st.write(f"Reach: {b['reach']:.0f} in")
        st.table(pd.DataFrame({name: profile(name)}))
        st.dataframe(record, hide_index=True)

with players:
    try:
        nfl.render()
    except Exception as error:
        st.error(f"Couldn't load NFL data: {error}")

with hoops:
    try:
        nba.render()
    except Exception as error:
        st.error(f"Couldn't load NBA data: {error}")

with courts:
    try:
        tennis.render()
    except Exception as error:
        st.error(f"Couldn't load tennis data: {error}")

with parlays:
    try:
        lays.render(ufc_fights)
    except Exception as error:
        st.error(f"Couldn't build lays: {error}")

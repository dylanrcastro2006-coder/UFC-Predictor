"""Injury reports, missed games and limited-snap games (nflverse)."""
import pandas as pd
import streamlit as st

import odds

BASE = "https://github.com/nflverse/nflverse-data/releases/download/"


@st.cache_data(ttl=3600, show_spinner="Checking injury reports...")
def tables(season):
    injuries = pd.read_csv(BASE + f"injuries/injuries_{season}.csv",
                           usecols=["week", "gsis_id", "report_status", "report_primary_injury"])
    snaps = pd.concat(pd.read_csv(BASE + f"snap_counts/snap_counts_{y}.csv",
                                  usecols=["season", "week", "game_type", "player", "team",
                                           "offense_snaps", "offense_pct"])
                      for y in (season - 1, season))
    snaps = snaps[(snaps["game_type"] == "REG") & (snaps["offense_snaps"] > 0)]
    snaps["name"] = snaps["player"].map(odds.key)
    games = pd.read_csv(BASE + "schedules/games.csv",
                        usecols=["season", "week", "game_type", "home_team", "away_team", "home_score"])
    return injuries, snaps, games[games["season"] == season]


def check(rows, season):
    """rows: one player's weekly stats. Returns status, missed games and healthy rows."""
    last = rows.iloc[-1]
    team, name = last["team"], odds.key(last["player_display_name"])
    info = dict(status=None, injury="", missed=0, limited=0, healthy=rows, note="")
    try:
        injuries, snaps, games = tables(season)
    except Exception:
        info["note"] = "Injury data is unavailable right now."
        return info
    mine = games[((games["home_team"] == team) | (games["away_team"] == team))]
    next_week = mine[mine["home_score"].isna()]["week"].min()
    report = injuries[(injuries["gsis_id"] == last["player_id"]) & (injuries["week"] == next_week)]
    if not report.empty and pd.notna(report.iloc[-1]["report_status"]):
        info["status"] = report.iloc[-1]["report_status"]
        info["injury"] = str(report.iloc[-1]["report_primary_injury"])
    played = snaps[(snaps["name"] == name) & (snaps["team"].isin(rows["team"].unique()))]
    now = played[played["season"] == season]
    done = mine[(mine["game_type"] == "REG") & mine["home_score"].notna()]
    if not now.empty:
        info["missed"] = int((~done["week"].isin(now[now["team"] == team]["week"])).sum())
    # under half his usual snap share: likely hurt or restricted that game
    short = played[played["offense_pct"] < 0.5 * played["offense_pct"].median()]
    bad = set(zip(short["season"], short["week"]))
    keep = [(s, w) not in bad for s, w in zip(rows["season"], rows["week"])]
    info["healthy"], info["limited"] = rows[keep], len(keep) - sum(keep)
    return info


def show(info):
    if info["note"]:
        return st.caption(info["note"])
    if info["status"] in ("Out", "Doubtful"):
        st.error(f"Listed {info['status']} ({info['injury']}) for the next game.")
    elif info["status"] == "Questionable":
        st.warning(f"Listed Questionable ({info['injury']}) for the next game.")
    else:
        st.caption("No game injury designation posted for the next game.")
    st.caption(f"Games missed this season: {info['missed']} (any reason). "
               f"Limited-snap games removed from ratings: {info['limited']}.")


def adjust(chance, status):
    """Questionable players: pull the estimate a third of the way to a coin flip."""
    return chance + (0.5 - chance) / 3 if status == "Questionable" and chance > 0.5 else chance

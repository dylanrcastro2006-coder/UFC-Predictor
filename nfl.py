"""NFL player tab. Data: nflverse (free, public)."""
import pandas as pd
import streamlit as st

BASE = "https://github.com/nflverse/nflverse-data/releases/download/"
STATS = {"passing_yards": "Pass yds", "passing_tds": "Pass TD",
         "rushing_yards": "Rush yds", "rushing_tds": "Rush TD",
         "receptions": "Catches", "receiving_yards": "Rec yds", "receiving_tds": "Rec TD"}
COLUMNS = ["player_id", "player_display_name", "position", "season", "week",
           "season_type", "team", "opponent_team", "fantasy_points",
           "fantasy_points_ppr", *STATS]


def season_now():
    today = pd.Timestamp.today()
    return today.year if today.month >= 9 else today.year - 1


@st.cache_resource(ttl=21600, show_spinner="Loading NFL stats (first time takes a minute)...")
def load():
    frames = []
    for year in range(1999, season_now() + 1):
        url = f"{BASE}stats_player/stats_player_week_{year}.csv"
        frames.append(pd.read_csv(url, usecols=COLUMNS))
    games = pd.read_csv(BASE + "schedules/games.csv")
    return pd.concat(frames, ignore_index=True), games


def matchup(data, games, player, scoring):
    last = player.iloc[-1]
    team, position, season = last["team"], last["position"], season_now()
    if last["season"] != season:
        return st.info("No games this season, so there is no matchup to rate.")
    today = pd.Timestamp.now(tz="America/Chicago").strftime("%Y-%m-%d")
    mine = games[(games["season"] == season) & games["home_score"].isna()
                 & (games["gameday"] >= today)
                 & ((games["home_team"] == team) | (games["away_team"] == team))]
    if mine.empty:
        return st.info("No upcoming game is scheduled for this team yet.")
    game = mine.sort_values("gameday").iloc[0]
    opponent = game["away_team"] if game["home_team"] == team else game["home_team"]
    st.subheader(f"Week {game['week']}: {team} vs. {opponent} ({game['gameday']})")
    if position not in ("QB", "RB", "WR", "TE"):
        return st.info("Matchup ratings cover QB, RB, WR and TE only.")

    # points each defense gives up per game to this position, this season
    rows = data[(data["season"] == season) & (data["season_type"] == "REG")
                & (data["position"] == position)]
    allowed = (rows.groupby(["opponent_team", "week"])[scoring].sum()
               .groupby("opponent_team").mean().sort_values(ascending=False))
    if opponent not in allowed:
        return st.info("Not enough data on this opponent.")
    rank = allowed.index.get_loc(opponent) + 1
    verdict = "Good" if rank <= 10 else "Tough" if rank > len(allowed) - 10 else "Average"
    st.metric("Fantasy matchup", verdict)
    st.write(f"{opponent} allows **{allowed[opponent]:.1f}** fantasy points per game to "
             f"{position}s (league average {allowed.mean():.1f}). "
             f"Rank {rank} of {len(allowed)}, where 1 is the easiest matchup.")
    st.caption("All players at the position combined. Injuries and weather are not included.")


def render():
    data, games = load()
    # one entry per player id, so people who share a name stay separate
    latest = data.drop_duplicates("player_id", keep="last").dropna(subset=["player_display_name"])
    latest = latest.sort_values("player_display_name").set_index("player_id")
    pid = st.selectbox(
        "Search for an NFL player", latest.index, index=None,
        format_func=lambda i: f"{latest.at[i, 'player_display_name']} "
                              f"({latest.at[i, 'position']}, {latest.at[i, 'team']})")
    ppr = st.radio("Scoring", ["PPR", "Standard"], horizontal=True) == "PPR"
    scoring = "fantasy_points_ppr" if ppr else "fantasy_points"
    if not pid:
        return
    player = data[data["player_id"] == pid].sort_values(["season", "week"])
    regular = player[player["season_type"] == "REG"]
    if regular.empty:
        return st.info("No regular season games for this player.")
    columns = [*STATS, scoring]
    this_year = regular[regular["season"] == season_now()]
    table = pd.DataFrame({
        "Career total": regular[columns].sum(),
        "Career per game": regular[columns].mean(),
        f"{season_now()} total": this_year[columns].sum(),
        f"{season_now()} per game": this_year[columns].mean(),
    }).rename(index={**STATS, scoring: "Fantasy pts"}).fillna(0)
    st.caption(f"Regular season, 1999 onward. Career games: {len(regular)}")
    st.dataframe(table.round(1))
    matchup(data, games, player, scoring)

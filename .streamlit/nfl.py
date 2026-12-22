"""NFL player tab. Data: nflverse (free, public)."""
import pandas as pd
import streamlit as st

import odds

BASE = "https://github.com/nflverse/nflverse-data/releases/download/"
STATS = {"passing_yards": "Pass yds", "passing_tds": "Pass TD",
         "rushing_yards": "Rush yds", "rushing_tds": "Rush TD",
         "receptions": "Catches", "receiving_yards": "Rec yds", "receiving_tds": "Rec TD"}
COLUMNS = ["player_id", "player_display_name", "position", "season", "week",
           "season_type", "team", "opponent_team", "fantasy_points",
           "fantasy_points_ppr", *STATS]
COLORS = {"Good": "#1e7d32", "Average": "#795548", "Tough": "#c62828"}


def badge(verdict):
    st.markdown(f"<div style='background:{COLORS[verdict]};color:white;padding:14px 18px;"
                f"border-radius:12px;font-size:1.3rem;font-weight:700;margin-bottom:12px'>"
                f"{verdict} matchup</div>", unsafe_allow_html=True)


def explain(rows, player, game, team, opponent, position, scoring, allowed, verdict):
    season = season_now()
    played = player[(player["season"] == season) & (player["season_type"] == "REG")]
    if played.empty:
        return st.info("No regular season games this season, so no projection.")
    average = played[scoring].mean()
    recent = played[scoring].tail(4).mean()
    base = 0.6 * average + 0.4 * recent
    # half weight on the opponent, because defense numbers are noisy
    defense = 1 + 0.5 * (allowed[opponent] / allowed.mean() - 1)
    projection = base * defense

    spread, total = game["spread_line"], game["total_line"]
    implied = None
    if pd.notna(spread) and pd.notna(total):  # positive spread = home favored
        implied = total / 2 + (spread if game["home_team"] == team else -spread) / 2
        projection *= 1 + 0.25 * (implied / (total / 2) - 1)

    spread_of_scores = played[scoring].std()
    left, middle, right = st.columns(3)
    left.metric("Projected fantasy points", f"{projection:.1f}", f"{projection - average:+.1f} vs. average")
    middle.metric("Season average", f"{average:.1f}")
    right.metric("Last 4 games", f"{recent:.1f}")
    if pd.notna(spread_of_scores):
        st.caption(f"Typical swing: about {spread_of_scores:.1f} points either way.")

    st.markdown("#### Why")
    gap = allowed[opponent] / allowed.mean() - 1
    reasons = [f"**Defense ({verdict.lower()}):** {opponent} allows {abs(gap):.0%} "
               f"{'more' if gap > 0 else 'fewer'} points to {position}s than average."]

    keys = {"QB": ["passing_yards", "passing_tds", "rushing_yards"],
            "RB": ["rushing_yards", "rushing_tds", "receptions", "receiving_yards"]
            }.get(position, ["receptions", "receiving_yards", "receiving_tds"])
    by_game = rows.groupby(["opponent_team", "week"])[keys].sum().groupby("opponent_team").mean()
    for k in keys:
        reasons.append(f"**{STATS[k]} allowed per game:** {by_game.at[opponent, k]:.1f} "
                       f"(league {by_game[k].mean():.1f})")

    trend = "up" if recent > average + 1 else "down" if recent < average - 1 else "steady"
    reasons.append(f"**Form:** trending {trend} over the last 4 games played.")
    if implied is not None:
        reasons.append(f"**Betting lines:** they imply about {implied:.0f} points for {team} "
                       f"in a game totaling {total}.")
    reasons.append(f"**Venue:** {'home' if game['home_team'] == team else 'away'} game "
                   "(shown for context, not in the projection).")
    st.markdown("\n".join(f"- {r}" for r in reasons))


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
    badge(verdict)
    st.write(f"{opponent} allows **{allowed[opponent]:.1f}** fantasy points per game to "
             f"{position}s (league average {allowed.mean():.1f}). "
             f"Rank {rank} of {len(allowed)}, where 1 is the easiest matchup.")
    explain(rows, player, game, team, opponent, position, scoring, allowed, verdict)
    st.caption("A simple estimate. Injuries, weather and depth chart changes are not included.")


PROPS = {"QB": ["passing_yards", "rushing_yards"],
         "RB": ["rushing_yards", "receiving_yards"],
         "WR": ["receiving_yards", "receptions"],
         "TE": ["receiving_yards", "receptions"]}
MARKETS = {"passing_yards": "player_pass_yds", "rushing_yards": "player_rush_yds",
           "receiving_yards": "player_reception_yds", "receptions": "player_receptions"}


def bets(player):
    last = player.iloc[-1]
    stats = PROPS.get(last["position"])
    if not stats or last["season"] != season_now():
        return
    st.markdown("#### Bet ratings")
    if not odds.api_key():
        return st.caption("Add an odds API key to see bet ratings.")
    # button so free credits are only spent when asked
    if not st.button("Check betting lines", key="props"):
        return
    try:
        lines = odds.player_props(last["team"], last["player_display_name"],
                                  [MARKETS[s] for s in stats])
    except Exception as error:
        return st.caption(f"Odds are unavailable: {error}")
    if not lines:
        return st.caption("No lines posted for this player yet.")
    for stat in stats:
        if MARKETS[stat] in lines:
            label, note = odds.rate_prop(player[stat], lines[MARKETS[stat]])
            odds.pill(label, f"**{STATS[stat]}** {note}")
    st.caption("Past hit rates don't include the price or injuries. No bet is safe.")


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
    bets(player)

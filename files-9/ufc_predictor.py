"""UFC win-probability model.
Setup:  pip install pandas numpy scikit-learn
Test:   python ufc_predictor.py
Pick:   python ufc_predictor.py "Fighter One" "Fighter Two"
"""
import sys
from collections import defaultdict
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, brier_score_loss, log_loss

# Daily-scraped copy of ufcstats.com
BASE = "https://raw.githubusercontent.com/Greco1899/scrape_ufc_stats/main/"
FEATURES = ["elo", "age", "reach", "experience", "win_rate", "recent",
            "strike_margin", "takedowns", "knockdowns", "control", "layoff"]


def load(name):
    df = pd.read_csv(BASE + name + ".csv")
    for c in df.select_dtypes(exclude="number"):
        df[c] = df[c].str.strip()
    return df


def landed(x):  # "7 of 13" -> 7
    try:
        return float(str(x).split(" of ")[0])
    except ValueError:
        return 0.0


def seconds(x):  # "1:05" -> 65
    try:
        m, s = str(x).split(":")
        return int(m) * 60 + int(s)
    except ValueError:
        return 0


def new_fighter():
    return dict(elo=1500.0, fights=0, wins=0, recent=[], secs=0, sig=0, absorbed=0,
                td=0, kd=0, ctrl=0, last=None)


def snapshot(name, s, bio, date):
    """What was known about a fighter BEFORE a given date."""
    mins = max(s["secs"] / 60, 15)  # floor stops tiny samples looking extreme
    b = bio.get(name, {})
    return dict(
        elo=s["elo"] / 100,
        age=(date - b["dob"]).days / 365.25 if pd.notna(b.get("dob")) else np.nan,
        reach=b.get("reach", np.nan),
        experience=np.log1p(s["fights"]),
        win_rate=(s["wins"] + 1) / (s["fights"] + 2),
        recent=np.mean(s["recent"][-3:]) if s["recent"] else 0.5,
        strike_margin=(s["sig"] - s["absorbed"]) / mins,
        takedowns=s["td"] / mins * 15,
        knockdowns=s["kd"] / mins * 15,
        control=s["ctrl"] / (mins * 60),
        layoff=(date - s["last"]).days / 365.25 if s["last"] is not None else 1.0,
    )


def diff(a, b):
    return [0.0 if pd.isna(a[f] - b[f]) else a[f] - b[f] for f in FEATURES]


def build():
    results, events = load("ufc_fight_results"), load("ufc_event_details")
    stats, tott = load("ufc_fight_stats"), load("ufc_fighter_tott")

    bio = {r.FIGHTER: dict(
        dob=pd.to_datetime(r.DOB, errors="coerce"),
        reach=pd.to_numeric(str(r.REACH).replace('"', ""), errors="coerce"))
        for r in tott.itertuples()}

    # total each fighter's rounds within each fight
    totals = defaultdict(lambda: np.zeros(4))  # sig strikes, takedowns, knockdowns, control
    for r in stats.to_dict("records"):
        totals[(r["EVENT"], r["BOUT"], r["FIGHTER"])] += np.nan_to_num(
            [landed(r["SIG.STR."]), landed(r["TD"]), float(r["KD"]), seconds(r["CTRL"])])

    events["DATE"] = pd.to_datetime(events["DATE"])
    fights = results.merge(events[["EVENT", "DATE"]], on="EVENT").sort_values("DATE", kind="stable")

    state = defaultdict(new_fighter)
    X, y, dates = [], [], []
    for r in fights.to_dict("records"):
        names = [n.strip() for n in r["BOUT"].split(" vs. ")]
        if len(names) != 2 or r["OUTCOME"] not in ("W/L", "L/W"):
            continue  # skip draws and no contests
        a, b = names
        date, won = r["DATE"], int(r["OUTCOME"] == "W/L")
        sa, sb = state[a], state[b]

        # record features first, THEN update: no peeking at the result
        X.append(diff(snapshot(a, sa, bio, date), snapshot(b, sb, bio, date)))
        y.append(won)
        dates.append(date)

        expected = 1 / (1 + 10 ** ((sb["elo"] - sa["elo"]) / 400))
        change = 48 * (won - expected)
        sa["elo"] += change
        sb["elo"] -= change

        rnd_secs = (int(r["ROUND"]) - 1) * 300 + seconds(r["TIME"])
        ta, tb = totals[(r["EVENT"], r["BOUT"], a)], totals[(r["EVENT"], r["BOUT"], b)]
        for s, own, opp, w in ((sa, ta, tb, won), (sb, tb, ta, 1 - won)):
            s["fights"] += 1
            s["wins"] += w
            s["recent"].append(w)
            s["secs"] += rnd_secs
            s["sig"] += own[0]
            s["absorbed"] += opp[0]
            s["td"] += own[1]
            s["kd"] += own[2]
            s["ctrl"] += own[3]
            s["last"] = date
    return np.array(X), np.array(y), pd.Series(dates), state, bio


def train(X, y):
    # mirror every fight so listing order can't influence the model
    model = LogisticRegression(C=0.1, fit_intercept=False, max_iter=5000)
    return model.fit(np.vstack([X, -X]), np.concatenate([y, 1 - y]))


def main():
    X, y, dates, state, bio = build()
    print(f"{len(y)} fights, latest {dates.max():%b %d, %Y}")

    test = dates >= dates.max() - pd.DateOffset(years=2)
    model = train(X[~test], y[~test])
    p = model.predict_proba(X[test])[:, 1]
    print(f"Test on last 2 years ({test.sum()} fights, unseen in training):")
    print(f"  accuracy {accuracy_score(y[test], p > 0.5):.1%} | log loss {log_loss(y[test], p):.3f}"
          f" (coin flip 0.693) | Brier {brier_score_loss(y[test], p):.3f}")
    conf = np.maximum(p, 1 - p)
    hit = (p > 0.5) == y[test]
    for lo, hi in ((0.5, 0.6), (0.6, 0.7), (0.7, 1.01)):
        m = (conf >= lo) & (conf < hi)
        if m.any():
            print(f"  picks rated {lo:.0%}-{min(hi, 1):.0%}: won {hit[m].mean():.0%} of {m.sum()}")

    if len(sys.argv) == 3:
        lookup = {n.lower(): n for n in state}
        try:
            a, b = (lookup[n.strip().lower()] for n in sys.argv[1:])
        except KeyError as e:
            sys.exit(f"Fighter not found: {e}. Use the spelling on ufcstats.com.")
        today = pd.Timestamp.today()
        x = [diff(snapshot(a, state[a], bio, today), snapshot(b, state[b], bio, today))]
        prob = train(X, y).predict_proba(x)[0, 1]
        print(f"\n{a}: {prob:.0%}   {b}: {1 - prob:.0%}")


if __name__ == "__main__":
    main()

"""
Reconcile the dbt metrics layer against an independent pandas calculation.

dbt defines each metric once, in SQL. This script computes the headline
metrics a second time, directly from the raw CSVs with pandas, and checks
that both give the same answer. If someone changes a SQL definition by
mistake (e.g. a 7-day window becomes 8 days), this check fails.

Run after `dbt build`:  python checks/reconcile.py
"""

import sys
from pathlib import Path

import duckdb
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
DB = ROOT / "dbt" / "voxly.duckdb"
DATA_END = pd.Timestamp("2026-11-24")  # must match var data_end in dbt_project.yml
TOLERANCE = 1e-9


def pandas_metrics() -> dict:
    users = pd.read_csv(RAW / "users.csv", parse_dates=["signup_ts"])
    events = pd.read_csv(RAW / "events.csv", parse_dates=["event_ts"])
    assignments = pd.read_csv(RAW / "assignments.csv")

    e = events.merge(users[["user_id", "signup_ts"]], on="user_id")
    age = e.event_ts - e.signup_ts

    first_voice = e[e.event_name == "voice_generated"].groupby("user_id").event_ts.min()
    first_sub = e[e.event_name == "subscription_started"].groupby("user_id").event_ts.min()
    u = users.set_index("user_id")

    activated = (first_voice.reindex(u.index) < u.signup_ts + pd.Timedelta(days=7)).fillna(False)
    paid = (first_sub.reindex(u.index) < u.signup_ts + pd.Timedelta(days=28)).fillna(False)

    voice_28 = e[(e.event_name == "voice_generated") & (age < pd.Timedelta(days=28))]
    chars_28 = voice_28.groupby("user_id").characters.sum().reindex(u.index).fillna(0)

    observed = u.signup_ts + pd.Timedelta(days=35) <= DATA_END
    active = e[e.event_name.isin(["session_start", "voice_generated"])]
    week = (active.event_ts - active.signup_ts).dt.total_seconds() // (7 * 24 * 3600)
    week_4_users = set(active.loc[week == 4, "user_id"])
    retained = u.index[observed].isin(week_4_users)

    exp = assignments[assignments.experiment_id == "onboarding_v2"]
    return {
        "users": len(u),
        "activation_rate_7d": activated.mean(),
        "paid_rate_28d": paid.mean(),
        "avg_characters_28d": chars_28.mean(),
        "week_4_retention": retained.mean(),
        "experiment_users": len(exp),
        "treatment_share": (exp.variant == "treatment").mean(),
    }


def dbt_metrics() -> dict:
    con = duckdb.connect(str(DB), read_only=True)
    row = con.execute("""
        select
            count(*),
            avg(is_activated_7d::int),
            avg(is_paid_28d::int),
            avg(characters_28d),
            avg(is_active_week_4::int)   -- nulls (week not observed) are ignored
        from dim_users
    """).fetchone()
    exp = con.execute("""
        select count(*), avg((variant = 'treatment')::int)
        from fct_experiment_users
    """).fetchone()
    con.close()
    keys = ["users", "activation_rate_7d", "paid_rate_28d", "avg_characters_28d", "week_4_retention"]
    return dict(zip(keys, row)) | {"experiment_users": exp[0], "treatment_share": exp[1]}


def main() -> int:
    expected, actual = pandas_metrics(), dbt_metrics()
    failed = False
    print(f"{'metric':<22}{'pandas':>14}{'dbt':>14}  result")
    for name, exp_value in expected.items():
        ok = abs(float(exp_value) - float(actual[name])) <= TOLERANCE * max(1, abs(exp_value))
        failed |= not ok
        print(f"{name:<22}{exp_value:>14.4f}{actual[name]:>14.4f}  {'OK' if ok else 'MISMATCH'}")
    print("\nAll metrics reconcile." if not failed else "\nReconciliation FAILED.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

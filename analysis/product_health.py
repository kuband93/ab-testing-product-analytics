"""
Product health: who activates, how fast, and who stays.

Reads only the dbt marts (dim_users, fct_user_weeks), so every number
uses the certified metric definitions. Saves charts to figures/ and prints
the tables behind them.

Baseline population: users who did NOT see the new onboarding (sign-ups before
the experiment + the control group). Treatment users are left out so the
baseline describes the current product, not the one being tested.

Run:  python analysis/product_health.py   (after dbt build)
"""

from pathlib import Path

import duckdb
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "dbt" / "voxly.duckdb"
IMG = ROOT / "figures"
IMG.mkdir(parents=True, exist_ok=True)

BLUE, GREY, ORANGE = "#2b6cb0", "#a0aec0", "#dd6b20"
plt.rcParams.update({"axes.spines.top": False, "axes.spines.right": False, "font.size": 10})

con = duckdb.connect(str(DB), read_only=True)
BASELINE = "from dim_users where coalesce(variant, 'control') = 'control'"


def query(sql: str):
    return con.execute(sql).df()


# ---- 1. Activation, paid conversion and retention by segment ----
segments = {}
for col in ["channel", "device"]:
    segments[col] = query(f"""
        select {col} as segment,
               count(*)                    as users,
               avg(is_activated_7d::int)   as activation,
               avg(is_paid_28d::int)       as paid,
               avg(is_active_week_4::int)  as week_4_retention
        {BASELINE}
        group by 1 order by activation desc
    """)
    print(f"\nBy {col}\n", segments[col].round(3).to_string(index=False))

overall = query(f"select avg(is_activated_7d::int) as a {BASELINE}").a[0]

fig, axes = plt.subplots(1, 2, figsize=(9, 3.2), gridspec_kw={"width_ratios": [4, 2]})
for ax, (col, df) in zip(axes, segments.items()):
    # blue = clearly above average, orange = clearly below, grey = within 1 point
    colors = [GREY if abs(v - overall) < 0.01 else BLUE if v > overall else ORANGE for v in df.activation]
    bars = ax.bar(df.segment, df.activation, color=colors)
    for b, v in zip(bars, df.activation):
        ax.text(b.get_x() + b.get_width() / 2, v, f"{v:.0%}", ha="center", va="bottom")
    ax.axhline(overall, color=GREY, ls="--", lw=1)
    ax.set_ylim(0, 0.6)
    ax.set_yticks([])
    ax.spines["left"].set_visible(False)
    ax.set_title(f"by {col}", loc="left")
axes[1].text(1.45, overall + 0.01, f"all users {overall:.0%}", color="#4a5568", fontsize=9, ha="right")
fig.suptitle("Activation rate (voice within 7 days), current onboarding", x=0.01, ha="left", fontweight="bold")
fig.tight_layout()
fig.savefig(IMG / "activation_by_segment.png", dpi=150)

# ---- 2. Time to first voice ----
days = query(f"""
    select date_diff('minute', signup_ts, first_voice_ts) / 1440.0 as d
    {BASELINE} and first_voice_ts is not null
""").d
print("\nDays from sign-up to first voice (users who ever generated one)\n",
      days.quantile([0.5, 0.75, 0.9, 0.99]).round(2).to_string())
print(f"Share of first voices within 1 day: {(days <= 1).mean():.1%}, within 7 days: {(days < 7).mean():.1%}")

fig, ax = plt.subplots(figsize=(8, 3.2))
ax.hist(days[days < 7], bins=np.arange(0, 7.01, 0.25), color=BLUE, label="within 7 days (counted as activated)")
ax.hist(days[days >= 7], bins=np.arange(7, 28.01, 0.25), color=GREY, label="later (not counted)")
ax.axvline(7, color=ORANGE, lw=1.5)
ax.text(7, ax.get_ylim()[1] * 0.9, "  7-day activation window", color=ORANGE)
ax.set_xlabel("days after sign-up")
ax.set_xticks(range(0, 29, 7))
ax.legend(frameon=False, loc="center right")
ax.set_title(f"When do users generate their first voice? {(days <= 1).mean():.0%} do it on day one",
             loc="left", fontweight="bold")
fig.tight_layout()
fig.savefig(IMG / "time_to_first_voice.png", dpi=150)

# ---- 3. Retention: activated vs not activated ----
ret = query(f"""
    select d.is_activated_7d, w.week_number,
           avg(w.is_active::int) as retention,
           count(*)              as users
    from fct_user_weeks as w
    join dim_users      as d using (user_id)
    where coalesce(d.variant, 'control') = 'control' and w.week_number <= 8
    group by 1, 2 order by 1, 2
""")
print("\nRetention by week, activated vs not\n",
      ret.pivot(index="week_number", columns="is_activated_7d", values="retention").round(3).to_string())

fig, ax = plt.subplots(figsize=(8, 3.2))
for flag, color, label in [(True, BLUE, "activated (voice within 7 days)"), (False, ORANGE, "not activated")]:
    d = ret[(ret.is_activated_7d == flag) & (ret.week_number >= 1)]
    ax.plot(d.week_number, d.retention, marker="o", color=color, label=label)
ax.set_ylim(0, None)
ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0%}"))
ax.set_xlabel("weeks after sign-up")
ax.legend(frameon=False)
ax.set_title("Share of users active each week", loc="left", fontweight="bold")
fig.tight_layout()
fig.savefig(IMG / "retention_by_activation.png", dpi=150)

# ---- 4. Pre-sign-up visits vs activation (why CUPED will help in Step 4) ----
visits = query(f"""
    select least(pre_signup_sessions, 6) as visits, count(*) as users,
           avg(is_activated_7d::int) as activation
    {BASELINE} group by 1 order by 1
""")
print("\nActivation by pre-sign-up visits (6 = 6 or more)\n", visits.round(3).to_string(index=False))

con.close()
print("\nSaved charts to", IMG)

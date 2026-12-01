"""How NFL quarterbacks run: scrambles vs designed runs, 2012 to present.

Streamlit app on top of the dbt marts in NFL_DB.ANALYTICS.

Run locally:  streamlit run app/streamlit_app.py
Connection settings come from environment variables (see .env.example) or,
on Streamlit Community Cloud, from st.secrets["snowflake"].
"""
import os

import altair as alt
import pandas as pd
import snowflake.connector
import streamlit as st
from cryptography.hazmat.primitives import serialization

st.set_page_config(page_title="NFL QB Rushing", page_icon="🏈", layout="wide")

RUN_TYPE_LABELS = {"qb_scramble": "QB scramble", "qb_designed": "QB designed run", "non_qb": "Non-QB run"}
RUN_COLORS = alt.Scale(domain=["QB scramble", "QB designed run", "Non-QB run"],
                       range=["#e4572e", "#1f5aa6", "#a0a0a0"])


# ---------- data access ----------

def _settings() -> dict:
    try:  # Streamlit Cloud: secrets; local runs have no secrets file and use env vars
        if "snowflake" in st.secrets:
            return dict(st.secrets["snowflake"])
    except Exception:
        pass
    return {
        "account": os.environ["SNOWFLAKE_ACCOUNT"],
        "user": os.environ["SNOWFLAKE_USER"],
        "private_key_path": os.environ["SNOWFLAKE_PRIVATE_KEY_PATH"],
        "role": os.environ.get("SNOWFLAKE_ROLE", "ACCOUNTADMIN"),
        "warehouse": os.environ.get("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
    }


@st.cache_resource
def get_connection():
    s = _settings()
    # Cloud secrets hold the key text; local runs point at the key file
    pem = s["private_key"].encode() if "private_key" in s else open(
        os.path.expanduser(s["private_key_path"]), "rb").read()
    key = serialization.load_pem_private_key(pem, password=None)
    return snowflake.connector.connect(
        account=s["account"], user=s["user"], role=s.get("role", "ACCOUNTADMIN"),
        warehouse=s.get("warehouse", "COMPUTE_WH"), database="NFL_DB", schema="ANALYTICS",
        private_key=key.private_bytes(serialization.Encoding.DER,
                                      serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()),
    )


@st.cache_data(ttl=3600)
def query(sql: str) -> pd.DataFrame:
    df = get_connection().cursor().execute(sql).fetch_pandas_all()
    df.columns = [c.lower() for c in df.columns]
    return df


league = query("select * from fct_league_rushing_season order by season")
league["run_label"] = league["run_type"].map(RUN_TYPE_LABELS)
qb = query("select * from fct_qb_rushing_season")
situations = query("select * from fct_qb_run_situations")
seasons = query("select * from dim_seasons order by season")

first_season, last_season = int(seasons.season.min()), int(seasons.season.max())
latest = seasons[seasons.season == last_season].iloc[0]
partial_note = (f"{last_season} is in progress (through week {int(latest.latest_week)})."
                if int(latest.latest_week) < 18 else "")


# ---------- header + headline numbers ----------

st.title("How NFL quarterbacks run")
st.caption(f"Scrambles vs designed QB runs, {first_season} to {last_season} regular seasons. "
           f"Data: nflverse play by play and rosters, loaded to Snowflake, modeled in dbt. {partial_note}")

qb_rows = league[league.run_type.isin(["qb_scramble", "qb_designed"])]
share_by_season = qb_rows.groupby("season").share_of_rushing_yards.sum()
last_full = last_season - 1 if partial_note else last_season
eff = (qb[qb.season >= last_full - 2]
       .groupby("run_type")
       .apply(lambda d: (d.total_epa.sum() / d.rushes.sum(), d.rushing_yards.sum() / d.rushes.sum()),
              include_groups=False))

c1, c2, c3, c4 = st.columns(4)
c1.metric(f"QB share of rushing yards, {first_season}", f"{share_by_season[first_season]:.1%}")
c2.metric(f"QB share of rushing yards, {last_full}", f"{share_by_season[last_full]:.1%}",
          f"{(share_by_season[last_full] - share_by_season[first_season]) * 100:+.1f} pts")
c3.metric(f"EPA per scramble, {last_full - 2}-{last_full}", f"{eff['qb_scramble'][0]:+.2f}")
c3.caption(f"{eff['qb_scramble'][1]:.1f} yards per run")
c4.metric(f"EPA per designed QB run, {last_full - 2}-{last_full}", f"{eff['qb_designed'][0]:+.2f}")
c4.caption(f"{eff['qb_designed'][1]:.1f} yards per run")


# ---------- 1. trend ----------

st.subheader("1. Is the growth in QB rushing coming from scrambles or designed runs?")
metric = st.radio("Measure", ["Share of all rushing yards", "Rushing yards per team game", "EPA per rush"],
                  horizontal=True)

if metric == "EPA per rush":
    chart = (alt.Chart(league)
             .mark_line(point=True)
             .encode(x=alt.X("season:O", title=None, axis=alt.Axis(labelAngle=0)),
                     y=alt.Y("epa_per_rush:Q", title="EPA per rush"),
                     color=alt.Color("run_label:N", scale=RUN_COLORS, title=None),
                     tooltip=["season", "run_label", alt.Tooltip("epa_per_rush:Q", format="+.3f"),
                              alt.Tooltip("rushes:Q", format=",")]))
    rule = alt.Chart(pd.DataFrame({"y": [0]})).mark_rule(strokeDash=[4, 4], color="gray").encode(y="y")
    st.altair_chart(chart + rule, use_container_width=True)
    st.caption("Scrambles have been the most efficient run in football every season; designed QB runs "
               "sit near zero, about the same as running back carries.")
else:
    field, fmt, title = (("share_of_rushing_yards", ".1%", "Share of all NFL rushing yards")
                         if metric.startswith("Share") else
                         ("yards_per_team_game", ".1f", "QB rushing yards per team game"))
    chart = (alt.Chart(qb_rows)
             .mark_area(opacity=0.85)
             .encode(x=alt.X("season:O", title=None, axis=alt.Axis(labelAngle=0)),
                     y=alt.Y(f"{field}:Q", stack="zero", title=title, axis=alt.Axis(format=fmt)),
                     color=alt.Color("run_label:N", title=None,
                                     scale=alt.Scale(domain=["QB scramble", "QB designed run"],
                                                     range=["#e4572e", "#1f5aa6"])),
                     order=alt.Order("run_label:N", sort="descending"),
                     tooltip=["season", "run_label", alt.Tooltip(f"{field}:Q", format=fmt)]))
    st.altair_chart(chart, use_container_width=True)
    st.caption(f"Scrambles grew steadily; designed QB runs peaked around 2020 to 2022 and have fallen back. "
               f"{partial_note}")


# ---------- 2. heat map ----------

st.subheader("2. When do QBs run on purpose?")
left, right = st.columns([3, 1])
season_range = left.slider("Seasons", first_season, last_season, (first_season, last_season))
teams = ["All teams"] + sorted(situations.offense_team.dropna().unique())
team = right.selectbox("Team", teams)

sit = situations[situations.season.between(*season_range)]
if team != "All teams":
    sit = sit[sit.offense_team == team]
grid = (sit.groupby(["down", "distance_bucket"], as_index=False)[["designed_runs", "qb_runs"]].sum())
grid["designed_share"] = grid.designed_runs / grid.qb_runs
grid["down_label"] = grid["down"].map({1: "1st down", 2: "2nd down", 3: "3rd down", 4: "4th down"})
grid["label"] = grid.apply(lambda r: f"{r.designed_share:.0%}\n(n={int(r.qb_runs)})", axis=1)

base = alt.Chart(grid).encode(
    x=alt.X("distance_bucket:O", sort=["1-2", "3-6", "7-10", "11+"], title="Yards to go",
            axis=alt.Axis(labelAngle=0)),
    y=alt.Y("down_label:O", title=None))
heat = base.mark_rect().encode(
    color=alt.Color("designed_share:Q", scale=alt.Scale(scheme="blues", domain=[0, 1]),
                    title="Designed share", legend=alt.Legend(format=".0%")),
    tooltip=["down_label", "distance_bucket", alt.Tooltip("designed_share:Q", format=".0%"),
             "designed_runs", "qb_runs"])
text = base.mark_text(fontSize=13).encode(
    text=alt.Text("designed_share:Q", format=".0%"),
    color=alt.condition("datum.designed_share > 0.55", alt.value("white"), alt.value("black")))
st.altair_chart((heat + text).properties(height=260), use_container_width=True)
st.caption("Share of QB runs that were designed rather than scrambles. Short yardage is mostly sneaks "
           "and options; long distances are mostly scrambles off pass plays.")


# ---------- 3. QB explorer ----------

st.subheader("3. Designed runners vs scramblers")
l, m, r = st.columns(3)
season_options = sorted(qb.season.unique(), reverse=True)
season_pick = l.selectbox("Season", season_options, index=season_options.index(last_full))
min_runs = m.slider("Minimum QB runs", 5, 100, 30, step=5)

season_qb = qb[qb.season == season_pick]
wide = (season_qb.pivot_table(index=["player_id", "player_name"], columns="run_type",
                              values=["rushes", "rushing_yards", "total_epa", "games_with_run"],
                              aggfunc="sum", fill_value=0))
wide.columns = [f"{a}_{b}" for a, b in wide.columns]
wide = wide.reset_index()
for col in ["rushes_qb_designed", "rushes_qb_scramble", "rushing_yards_qb_designed",
            "rushing_yards_qb_scramble", "total_epa_qb_designed", "total_epa_qb_scramble"]:
    if col not in wide:
        wide[col] = 0
team_of = season_qb.groupby("player_id").team.agg(lambda s: s.mode().iat[0])
games = season_qb.groupby("player_id").games_with_run.max()
wide["team"] = wide.player_id.map(team_of)
wide["games"] = wide.player_id.map(games)
wide["qb_runs"] = wide.rushes_qb_designed + wide.rushes_qb_scramble
wide["rushing_yards"] = wide.rushing_yards_qb_designed + wide.rushing_yards_qb_scramble
wide["rushing_epa"] = wide.total_epa_qb_designed + wide.total_epa_qb_scramble
wide["designed_per_game"] = wide.rushes_qb_designed / wide.games
wide["scrambles_per_game"] = wide.rushes_qb_scramble / wide.games
wide["designed_share"] = wide.rushes_qb_designed / wide.qb_runs * 100
wide = wide[wide.qb_runs >= min_runs]
r.metric("QBs shown", len(wide))

scatter = (alt.Chart(wide)
           .mark_circle(opacity=0.8, stroke="white", strokeWidth=0.5)
           .encode(x=alt.X("designed_per_game:Q", title="Designed runs per game",
                         scale=alt.Scale(domain=[0, float(wide.designed_per_game.max()) * 1.25 + 0.1])),
                   y=alt.Y("scrambles_per_game:Q", title="Scrambles per game"),
                   size=alt.Size("rushing_yards:Q", title="Rushing yards", scale=alt.Scale(range=[30, 900])),
                   color=alt.Color("rushing_epa:Q", title="Rushing EPA",
                                   scale=alt.Scale(scheme="redblue", domainMid=0)),
                   tooltip=["player_name", "team", "qb_runs", "rushing_yards",
                            alt.Tooltip("rushing_epa:Q", format="+.1f"),
                            alt.Tooltip("designed_share:Q", format=".0f", title="designed %")]))
labels = (alt.Chart(wide.nlargest(10, "rushing_yards"))
          .mark_text(align="left", dx=8, fontSize=11)
          .encode(x="designed_per_game:Q", y="scrambles_per_game:Q", text="player_name:N"))
st.altair_chart((scatter + labels).properties(height=430), use_container_width=True)

table = (wide[["player_name", "team", "qb_runs", "rushes_qb_designed", "rushes_qb_scramble",
               "designed_share", "rushing_yards", "rushing_epa"]]
         .sort_values("rushing_yards", ascending=False)
         .rename(columns={"player_name": "QB", "team": "Team", "qb_runs": "QB runs",
                          "rushes_qb_designed": "Designed", "rushes_qb_scramble": "Scrambles",
                          "designed_share": "Designed %", "rushing_yards": "Rush yds",
                          "rushing_epa": "Rush EPA"}))
st.dataframe(table, hide_index=True, use_container_width=True,
             column_config={"Designed %": st.column_config.ProgressColumn(format="%.0f%%", min_value=0,
                                                                          max_value=100),
                            "Rush EPA": st.column_config.NumberColumn(format="%+.1f"),
                            "Rush yds": st.column_config.NumberColumn(format="%d")})

st.caption("QBs are identified by roster position for that season (nflverse rosters) and grouped by "
           "GSIS player ID. Kneel-downs and two-point tries are excluded. EPA = expected points added.")

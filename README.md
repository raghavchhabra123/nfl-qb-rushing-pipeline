# How NFL Quarterbacks Run: Scrambles vs Designed Runs

An end to end data pipeline on NFL play by play data, 2012 to the current season. Python pulls nflverse data into Snowflake, dbt models and tests it, Airflow refreshes it every week, and a Streamlit app shows the results.

The question comes from a chart I made for my Data Viz class: quarterbacks went from gaining 1 of every 13 NFL rushing yards in 2007 to about 1 in 6 now. This project splits that growth into **scrambles** (a called pass play where the QB takes off) and **designed runs** (sneaks, options and QB draws) to see which one is driving it.

![Trend chart](docs/images/app_trend.png)

## What I found

The growth comes from scrambles. Scrambles went from 8.4% of all rushing yards in 2012 to 12.7% in 2024 and 2025. Designed QB runs rose to about 6% in 2020 and 2022 and have since dropped back to around 3%.

Scrambles are also the most efficient run in football. In 2025 they averaged +0.40 EPA and 7.5 yards per carry. Designed QB runs averaged about 0.0 EPA and 2.8 yards, close to non QB carries (−0.02 EPA, 4.4 yards).

Designed runs are a short yardage tool. Across 2012 to 2026, 84% of QB runs on 3rd and 1 to 2 were designed, compared with 13% on 3rd and 7 to 10.

## Pipeline

```mermaid
flowchart LR
    A[nflverse GitHub releases<br/>play by play + rosters] -->|ingest/load_nflverse.py| B[(Snowflake<br/>NFL_DB.RAW)]
    B -->|dbt staging views| C[(NFL_DB.ANALYTICS<br/>stg_*)]
    C -->|dbt marts + tests| D[(dim_* / fct_*)]
    D --> E[Streamlit app]
    F{{Airflow<br/>weekly DAG}} -.runs.-> A
    F -.runs.-> C
    F -.verifies.-> D
```

| Step | Tool | What it does |
|---|---|---|
| Extract + load | Python ([`ingest/load_nflverse.py`](ingest/load_nflverse.py)) | Downloads each season's play by play (about 48k plays) and roster from nflverse and loads them unchanged into `NFL_DB.RAW`. A season is reloaded in one transaction (stage table, then delete and insert), so reruns never duplicate rows. |
| Storage | Snowflake | `RAW` holds the source data, about 707k plays and 43k roster rows. `ANALYTICS` holds the dbt models. |
| Transform | dbt ([`nfl_dbt/`](nfl_dbt)) | 2 staging views and 6 mart tables, 31 data tests, and a source freshness check. |
| Orchestration | Airflow ([`airflow/`](airflow)) | `nfl_weekly_pipeline` runs every Tuesday after Monday Night Football: reload current season, then `dbt build`, a Snowflake check query, and a results log. |
| App | Streamlit ([`app/streamlit_app.py`](app/streamlit_app.py)) | Trend chart, down and distance heat map, and a QB explorer, all filterable. |

## dbt models

![dbt lineage](docs/images/dbt_lineage.png)

**Staging (views)**

`stg_play_by_play` keeps regular season rush plays and removes kneel-downs and two point tries, the same rules as my Data Viz chart, since neither is a real rushing attempt. `stg_rosters` keeps one row per player per season with that season's position.

**Marts (tables)**

| Model | Grain | Purpose |
|---|---|---|
| `dim_players` | player (gsis_id) | Name and latest position, used as display labels |
| `dim_seasons` | season | Games and team games for per game rates |
| `fct_rushes` | rush play | Each rush labeled `qb_scramble`, `qb_designed` or `non_qb` |
| `fct_qb_rushing_season` | QB, season, run type | Volume and efficiency per QB |
| `fct_league_rushing_season` | season, run type | Share of all rushing yards (trend chart) |
| `fct_qb_run_situations` | season, team, down, distance | Designed vs scramble counts (heat map) |

A rush is a QB run when the ball carrier's roster position that season is QB. The scramble flag comes from nflverse. Everything is joined and grouped on the GSIS player ID, and names are only attached as labels after aggregation. EPA stays NULL when nflverse has no value, so averages skip it instead of counting it as 0.

**Tests**

Every primary key is checked with unique and not_null, or with `dbt_utils.unique_combination_of_columns` for composite keys. There are also accepted_values tests on run type, down and distance bucket, relationships from the facts to `dim_players` and `dim_seasons`, and `accepted_range` tests on rushes and shares.

Two singular tests guard the classification:

1. [`assert_rushers_match_roster`](nfl_dbt/tests/assert_rushers_match_roster.sql) fails if more than 1% of a season's rushers are missing from that season's roster.
2. [`assert_qb_share_reasonable`](nfl_dbt/tests/assert_qb_share_reasonable.sql) fails if the QB share of rushing yards leaves the 5% to 25% range.

**Validation**

The QB share of rushing yards matches my Data Viz chart exactly: 11.7% in 2012, 17.5% in 2024 and 16.0% in 2025. Individual totals run slightly above official stats, for example Lamar Jackson in 2019 at 1,226 here vs 1,206 officially. That's because official rushing stats count kneel-downs as rushes for negative yards, and this project leaves them out on purpose.

## Airflow

![Airflow run](docs/images/airflow_run.png)

The DAG has four tasks:

1. `extract_load_current_season` (PythonOperator) reloads the in-progress season with the same loader used for the backfill.
2. `dbt_build` (BashOperator) runs `dbt deps` and `dbt build`, which runs all models and all tests.
3. `verify_snowflake` (SQLExecuteQueryOperator) returns the latest season and week, the number of rush plays, and the QB share.
4. `report_results` (PythonOperator) prints those results with the load counts in the task log.

The DAG has retries (1 after 5 minutes), `catchup=False`, and `max_active_runs=1`. That last setting came from an early test, where a manual run and a scheduled run overlapped and one deleted the other's dbt packages. The dbt project and loader are mounted into the containers from the repo (`docker-compose.override.yml`), so Airflow always runs the same code as the rest of the project.

## App

![Heat map](docs/images/app_heatmap.png)
![QB explorer](docs/images/app_qb_explorer.png)

## Running it

You need Python 3.11+, dbt-snowflake, a Snowflake user with key pair auth, and for Airflow, the Astro CLI with Docker.

```bash
# 1. settings: copy and fill in (never commit .env)
cp .env.example .env && set -a && source .env && set +a

# 2. load raw data
python -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python ingest/load_nflverse.py --seasons 2012-2026

# 3. transform + test (profile: copy nfl_dbt/profiles.yml.example to ~/.dbt/profiles.yml)
cd nfl_dbt && dbt deps && dbt build && dbt docs generate && cd ..

# 4. app
.venv/bin/streamlit run app/streamlit_app.py

# 5. weekly orchestration
cd airflow && cp .env.example .env    # fill in, and put the key at airflow/include/rsa_key.p8
astro dev start                        # UI at http://localhost:8080 or the URL it prints
```

## Repo layout

```
ingest/      Python extract + load
nfl_dbt/     dbt project (models/staging, models/marts, tests)
airflow/     Astro project with the weekly DAG
app/         Streamlit app
docs/images/ screenshots used in this README
```

## Changes from my HW4 plan

My HW4 plan used S3 and Fivetran for loading and Tableau for the dashboard. I switched to a Python loader so the Airflow DAG could own the whole weekly refresh, from download through tests, without depending on a separate sync. I switched to Streamlit so the dashboard reads the Snowflake marts directly and lives in the repo as code. I also changed how QBs are identified: the plan used anyone with 20+ pass attempts, and the project uses roster position, which is more accurate.

Data: [nflverse](https://github.com/nflverse/nflverse-data) play by play and rosters. Built for MLDS 430 Data Warehousing, Northwestern, Fall 2026.

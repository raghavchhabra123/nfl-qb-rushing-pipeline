"""Weekly NFL QB rushing pipeline: nflverse -> Snowflake -> dbt -> verify.

Runs every Tuesday morning, after Monday Night Football, when nflverse has
published the week's play by play. Each run:

1. extract_load_current_season  reloads the in-progress season's play by play and
                                roster into NFL_DB.RAW (idempotent per season)
2. dbt_build                    rebuilds the staging views and mart tables and runs
                                all dbt tests (dbt build = run + test)
3. verify_snowflake             checks the marts picked up the new week
4. report_results               prints the load counts and verification to the log
"""
import sys
from datetime import datetime, timedelta

from airflow import DAG
from airflow.providers.common.sql.operators.sql import SQLExecuteQueryOperator
from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.python import PythonOperator

INCLUDE = "/usr/local/airflow/include"

default_args = {
    "owner": "raghav",
    "retries": 1,
    "retry_delay": timedelta(minutes=5),
}


def extract_load_current_season():
    """Run the same loader used for the backfill, for the current season only."""
    sys.path.insert(0, f"{INCLUDE}/ingest")
    import load_nflverse

    season = load_nflverse.current_season()
    counts = load_nflverse.main([season])[season]
    print(f"Loaded season {season}: {counts}")
    return {"season": season, **counts}


def report_results(**context):
    ti = context["ti"]
    load = ti.xcom_pull(task_ids="extract_load_current_season")
    season, latest_week, rushes, qb_share = ti.xcom_pull(task_ids="verify_snowflake")[0]
    print("=" * 60)
    print(f"Season {load['season']} reloaded: {load['PLAY_BY_PLAY']:,} plays, "
          f"{load['ROSTERS']:,} roster rows")
    print(f"Marts now cover season {season} through week {latest_week}")
    print(f"{rushes:,} rush plays this season; QB share of rushing yards {qb_share:.1%}")
    print("=" * 60)


with DAG(
    "nfl_weekly_pipeline",
    description="nflverse -> Snowflake -> dbt build -> verify, every Tuesday",
    schedule="0 14 * * 2",            # Tuesdays 14:00 UTC (8am Central)
    start_date=datetime(2026, 12, 1),
    catchup=False,
    max_active_runs=1,                # runs share the dbt folder and reload the same season
    default_args=default_args,
    tags=["nfl", "dbt", "snowflake"],
) as dag:

    extract_load = PythonOperator(
        task_id="extract_load_current_season",
        python_callable=extract_load_current_season,
    )

    # target/ and logs go to /tmp so the run doesn't write into the mounted repo
    dbt_build = BashOperator(
        task_id="dbt_build",
        bash_command=(
            f"cd {INCLUDE}/nfl_dbt && "
            f"dbt deps --profiles-dir {INCLUDE}/dbt_profiles && "
            f"dbt build --profiles-dir {INCLUDE}/dbt_profiles "
            "--target-path /tmp/dbt_target --log-path /tmp/dbt_logs"
        ),
    )

    verify = SQLExecuteQueryOperator(
        task_id="verify_snowflake",
        conn_id="snowflake_default",
        sql="""
            SELECT s.season,
                   s.latest_week,
                   (SELECT COUNT(*) FROM NFL_DB.ANALYTICS.FCT_RUSHES r WHERE r.season = s.season),
                   (SELECT SUM(share_of_rushing_yards) FROM NFL_DB.ANALYTICS.FCT_LEAGUE_RUSHING_SEASON l
                     WHERE l.season = s.season AND l.run_type <> 'non_qb')
            FROM NFL_DB.ANALYTICS.DIM_SEASONS s
            ORDER BY s.season DESC
            LIMIT 1
        """,
        do_xcom_push=True,
    )

    report = PythonOperator(task_id="report_results", python_callable=report_results)

    extract_load >> dbt_build >> verify >> report

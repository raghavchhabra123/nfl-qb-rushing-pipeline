"""Extract + load: nflverse play-by-play and rosters -> Snowflake raw tables.

Downloads each season's public nflverse release files, keeps the columns the
project needs, and loads them unchanged into NFL_DB.RAW. All filtering and
cleaning happens later in dbt (ELT).

Loads are idempotent per season: the season's rows are deleted and reloaded,
so rerunning a season (e.g. the in-progress one every week) never duplicates.

Usage:
    python ingest/load_nflverse.py --seasons 2012-2026   # backfill
    python ingest/load_nflverse.py --current             # weekly refresh

Snowflake connection settings come from environment variables
(see .env.example): SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER,
SNOWFLAKE_PRIVATE_KEY_PATH, SNOWFLAKE_ROLE, SNOWFLAKE_WAREHOUSE.
"""
import argparse
import datetime as dt
import io
import os
import ssl
import urllib.request

import certifi
import pandas as pd
import snowflake.connector
from cryptography.hazmat.primitives import serialization
from snowflake.connector.pandas_tools import write_pandas

RELEASES = "https://github.com/nflverse/nflverse-data/releases/download"
DATABASE, SCHEMA = "NFL_DB", "RAW"

# Columns kept from the ~370-column play-by-play file
PBP_COLUMNS = {
    "game_id": "VARCHAR", "play_id": "NUMBER", "season": "NUMBER", "season_type": "VARCHAR",
    "week": "NUMBER", "game_date": "VARCHAR", "posteam": "VARCHAR", "defteam": "VARCHAR",
    "home_team": "VARCHAR", "away_team": "VARCHAR", "qtr": "NUMBER", "down": "NUMBER",
    "ydstogo": "NUMBER", "yardline_100": "NUMBER", "play_type": "VARCHAR",
    "rush_attempt": "NUMBER", "pass_attempt": "NUMBER", "qb_dropback": "NUMBER",
    "qb_scramble": "NUMBER", "qb_kneel": "NUMBER", "two_point_attempt": "NUMBER",
    "rusher_player_id": "VARCHAR", "rusher_player_name": "VARCHAR",
    "rushing_yards": "FLOAT", "yards_gained": "FLOAT", "epa": "FLOAT", "success": "FLOAT",
    "first_down_rush": "NUMBER", "rush_touchdown": "NUMBER", "fumble_lost": "NUMBER",
    "run_location": "VARCHAR", "run_gap": "VARCHAR", "score_differential": "FLOAT", "wp": "FLOAT",
}
ROSTER_COLUMNS = {
    "season": "NUMBER", "gsis_id": "VARCHAR", "full_name": "VARCHAR", "position": "VARCHAR",
    "depth_chart_position": "VARCHAR", "team": "VARCHAR", "status": "VARCHAR",
    "birth_date": "VARCHAR", "entry_year": "NUMBER",
}
TABLES = {"PLAY_BY_PLAY": ("pbp/play_by_play_{season}.csv.gz", PBP_COLUMNS),
          "ROSTERS": ("rosters/roster_{season}.csv", ROSTER_COLUMNS)}

SSL_CONTEXT = ssl.create_default_context(cafile=certifi.where())


def current_season(today: dt.date | None = None) -> int:
    """NFL seasons start in September; January/February games belong to the prior season."""
    today = today or dt.date.today()
    return today.year if today.month >= 3 else today.year - 1


def parse_seasons(spec: str) -> list[int]:
    if "-" in spec:
        start, end = (int(x) for x in spec.split("-"))
        return list(range(start, end + 1))
    return [int(x) for x in spec.split(",")]


def download(path: str) -> pd.DataFrame:
    url = f"{RELEASES}/{path}"
    with urllib.request.urlopen(url, timeout=120, context=SSL_CONTEXT) as resp:
        raw = resp.read()
    compression = "gzip" if path.endswith(".gz") else None
    return pd.read_csv(io.BytesIO(raw), compression=compression, low_memory=False)


def connect():
    with open(os.path.expanduser(os.environ["SNOWFLAKE_PRIVATE_KEY_PATH"]), "rb") as f:
        key = serialization.load_pem_private_key(f.read(), password=None)
    return snowflake.connector.connect(
        account=os.environ["SNOWFLAKE_ACCOUNT"],
        user=os.environ["SNOWFLAKE_USER"],
        private_key=key.private_bytes(serialization.Encoding.DER,
                                      serialization.PrivateFormat.PKCS8,
                                      serialization.NoEncryption()),
        role=os.environ.get("SNOWFLAKE_ROLE", "ACCOUNTADMIN"),
        warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE", "COMPUTE_WH"),
    )


def ensure_tables(cur) -> None:
    cur.execute(f"CREATE DATABASE IF NOT EXISTS {DATABASE}")
    cur.execute(f"CREATE SCHEMA IF NOT EXISTS {DATABASE}.{SCHEMA}")
    for table, (_, columns) in TABLES.items():
        cols = ", ".join(f"{c.upper()} {t}" for c, t in columns.items())
        cur.execute(f"CREATE TABLE IF NOT EXISTS {DATABASE}.{SCHEMA}.{table} "
                    f"({cols}, _LOADED_AT TIMESTAMP_NTZ)")


def load_season(conn, season: int) -> dict[str, int]:
    counts = {}
    loaded_at = pd.Timestamp.now(tz="UTC").tz_localize(None)
    for table, (path, columns) in TABLES.items():
        df = download(path.format(season=season))
        df = df.reindex(columns=list(columns))   # missing columns -> NULL, extra dropped
        df["_loaded_at"] = loaded_at
        df.columns = [c.upper() for c in df.columns]
        # Upload to a scratch table first (write_pandas runs DDL, which would end a
        # transaction), then swap the season's rows in one transaction so readers
        # never see a half-loaded season and concurrent loads can't duplicate rows.
        stage = f"_STAGE_{table}_{season}"
        ok, _, nrows, _ = write_pandas(conn, df, stage, database=DATABASE, schema=SCHEMA,
                                       quote_identifiers=False, use_logical_type=True,
                                       auto_create_table=True, overwrite=True, table_type="transient")
        if not ok:
            raise RuntimeError(f"write_pandas failed for {table} {season}")
        cur = conn.cursor()
        target, staged = f"{DATABASE}.{SCHEMA}.{table}", f"{DATABASE}.{SCHEMA}.{stage}"
        cur.execute("BEGIN")
        cur.execute(f"DELETE FROM {target} WHERE SEASON = %s", (season,))
        cur.execute(f"INSERT INTO {target} ({', '.join(df.columns)}) "
                    f"SELECT {', '.join(df.columns)} FROM {staged}")
        cur.execute("COMMIT")
        cur.execute(f"DROP TABLE IF EXISTS {staged}")
        counts[table] = nrows
    return counts


def main(seasons: list[int]) -> dict[int, dict[str, int]]:
    conn = connect()
    try:
        ensure_tables(conn.cursor())
        results = {}
        for season in seasons:
            results[season] = load_season(conn, season)
            print(f"{season}: {results[season]}", flush=True)
        return results
    finally:
        conn.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--seasons", help="e.g. 2012-2026 or 2024,2025")
    group.add_argument("--current", action="store_true", help="reload the in-progress season")
    args = parser.parse_args()
    main([current_season()] if args.current else parse_seasons(args.seasons))

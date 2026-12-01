-- One row per regular season, with the game counts used for per-game rates.
select
    season,
    count(distinct game_id)       as games,
    count(distinct game_id) * 2   as team_games,
    max(week)                     as latest_week,
    max(game_date)                as latest_game_date
from {{ ref('stg_play_by_play') }}
group by season

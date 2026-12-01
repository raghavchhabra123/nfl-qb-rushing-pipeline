-- Regular season rushing plays, one row per play.
-- Same exclusions as my Data Viz chart: QB kneel-downs and two-point tries
-- are not real rushing attempts, so they are removed here.
with source as (
    select * from {{ source('nflverse', 'play_by_play') }}
)

select
    game_id,
    play_id::integer                         as play_id,
    season::integer                          as season,
    week::integer                            as week,
    try_to_date(game_date)                   as game_date,
    posteam                                  as offense_team,
    defteam                                  as defense_team,
    down::integer                            as down,
    ydstogo::integer                         as yards_to_go,
    yardline_100::integer                    as yards_from_end_zone,
    rusher_player_id                         as rusher_id,
    coalesce(qb_scramble, 0) = 1             as is_scramble,
    rushing_yards,
    epa,                                     -- NULL when nflverse has no EPA, not 0
    success                                  as is_success,
    coalesce(rush_touchdown, 0)::integer     as is_touchdown,
    coalesce(first_down_rush, 0)::integer    as is_first_down,
    coalesce(fumble_lost, 0)::integer        as is_fumble_lost,
    run_location,
    run_gap,
    score_differential,
    wp                                       as win_probability
from source
where season_type = 'REG'
  and rush_attempt = 1
  and coalesce(qb_kneel, 0) = 0
  and coalesce(two_point_attempt, 0) = 0

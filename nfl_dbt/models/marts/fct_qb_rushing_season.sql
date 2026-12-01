-- One row per QB per season per run type (scramble or designed).
-- Aggregated on player_id; the name is attached afterwards as a label.
with qb_rushes as (
    select * from {{ ref('fct_rushes') }}
    where run_type in ('qb_scramble', 'qb_designed')
),

agg as (
    select
        rusher_id                               as player_id,
        season,
        run_type,
        mode(offense_team)                      as team,
        count(*)                                as rushes,
        count(distinct game_id)                 as games_with_run,
        sum(rushing_yards)                      as rushing_yards,
        avg(rushing_yards)                      as yards_per_rush,
        sum(epa)                                as total_epa,
        avg(epa)                                as epa_per_rush,       -- AVG skips NULL EPA
        avg(is_success)                         as success_rate,
        sum(is_first_down)                      as first_downs,
        sum(is_touchdown)                       as touchdowns
    from qb_rushes
    group by rusher_id, season, run_type
)

select
    a.*,
    d.player_name
from agg a
left join {{ ref('dim_players') }} d on d.player_id = a.player_id

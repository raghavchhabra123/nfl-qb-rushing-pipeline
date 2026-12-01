-- League-wide rushing by season and run type, with each type's share of all
-- rushing yards. This drives the trend chart (QB scrambles vs designed runs).
with by_type as (
    select
        season,
        run_type,
        count(*)               as rushes,
        sum(rushing_yards)     as rushing_yards,
        avg(epa)               as epa_per_rush,
        avg(is_success)        as success_rate
    from {{ ref('fct_rushes') }}
    group by season, run_type
)

select
    b.season,
    b.run_type,
    b.rushes,
    b.rushing_yards,
    b.rushing_yards / sum(b.rushing_yards) over (partition by b.season)   as share_of_rushing_yards,
    b.rushing_yards / s.team_games                                         as yards_per_team_game,
    b.rushes / s.team_games                                                as rushes_per_team_game,
    b.epa_per_rush,
    b.success_rate
from by_type b
join {{ ref('dim_seasons') }} s on s.season = b.season

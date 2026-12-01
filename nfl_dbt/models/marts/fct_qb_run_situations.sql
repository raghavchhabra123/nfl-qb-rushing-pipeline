-- QB runs by situation (season, team, down, distance) for the heat map.
-- Counts are stored so the app can re-aggregate across any season/team filter.
select
    season,
    offense_team,
    down,
    distance_bucket,
    count_if(run_type = 'qb_designed')    as designed_runs,
    count_if(run_type = 'qb_scramble')    as scrambles,
    count(*)                              as qb_runs
from {{ ref('fct_rushes') }}
where run_type in ('qb_scramble', 'qb_designed')
  and down is not null
group by season, offense_team, down, distance_bucket

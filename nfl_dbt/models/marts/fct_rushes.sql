-- One row per rush play. The rusher's position comes from that season's roster
-- (joined on gsis_id + season), and each run is labeled:
--   qb_scramble : QB ran on a called pass play (nflverse qb_scramble flag)
--   qb_designed : QB ran on a called run (sneaks, options, draws)
--   non_qb      : any other rusher, or a rusher missing from the roster
select
    p.game_id,
    p.play_id,
    p.season,
    p.week,
    p.game_date,
    p.offense_team,
    p.defense_team,
    p.down,
    p.yards_to_go,
    case
        when p.yards_to_go <= 2  then '1-2'
        when p.yards_to_go <= 6  then '3-6'
        when p.yards_to_go <= 10 then '7-10'
        else '11+'
    end                                         as distance_bucket,
    p.yards_from_end_zone,
    p.yards_from_end_zone <= 20                 as is_red_zone,
    p.rusher_id,
    r.position                                  as rusher_position,
    case
        when r.position = 'QB' and p.is_scramble then 'qb_scramble'
        when r.position = 'QB'                   then 'qb_designed'
        else 'non_qb'
    end                                         as run_type,
    p.rushing_yards,
    p.epa,
    p.is_success,
    p.is_touchdown,
    p.is_first_down,
    p.is_fumble_lost,
    p.run_location,
    p.score_differential,
    p.win_probability
from {{ ref('stg_play_by_play') }} p
left join {{ ref('stg_rosters') }} r
  on r.player_id = p.rusher_id
 and r.season    = p.season

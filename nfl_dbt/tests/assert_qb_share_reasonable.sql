-- QBs have gained between roughly 8% and 20% of NFL rushing yards each season
-- since 2012 (my Data Viz chart: 11.7% in 2012, 16.0% in 2025). A value outside
-- 5% to 25% means the QB classification broke.
select season, sum(share_of_rushing_yards) as qb_share
from {{ ref('fct_league_rushing_season') }}
where run_type in ('qb_scramble', 'qb_designed')
group by season
having qb_share not between 0.05 and 0.25

-- Fails if more than 1% of a season's rushes have a rusher ID that is not on
-- that season's roster (an ID mapping problem would misclassify QB runs).
select
    season,
    count_if(rusher_id is not null and rusher_position is null) / count(*) as unmatched_rate
from {{ ref('fct_rushes') }}
group by season
having unmatched_rate > 0.01

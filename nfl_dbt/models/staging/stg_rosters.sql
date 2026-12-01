-- One row per player per season. Position comes from that season's roster,
-- so a player who changed positions is classified by the role he had that year.
with source as (
    select * from {{ source('nflverse', 'rosters') }}
    where gsis_id is not null
)

select
    season::integer        as season,
    gsis_id                as player_id,
    full_name              as player_name,
    position,
    team
from source
qualify row_number() over (partition by season, gsis_id order by _loaded_at desc, team) = 1

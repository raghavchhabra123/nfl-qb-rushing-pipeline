-- One row per player (gsis_id). Name and position come from the player's most
-- recent roster season and are display labels only; joins use player_id.
select
    player_id,
    player_name,
    position        as latest_position,
    team            as latest_team,
    first_season,
    last_season
from (
    select
        *,
        min(season) over (partition by player_id) as first_season,
        max(season) over (partition by player_id) as last_season
    from {{ ref('stg_rosters') }}
)
qualify row_number() over (partition by player_id order by season desc) = 1

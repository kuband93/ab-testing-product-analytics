-- One row per user and week since sign-up, for every week fully observed.
-- is_active = the user started a session or generated a voice that week.
-- Retention for any segment = average of is_active, after joining dim_users.
{% set data_end = "timestamp '" ~ var('data_end') ~ "'" %}

with weeks as (
    select range as week_number from range(0, 12)
)

select
    u.user_id,
    w.week_number,
    a.user_id is not null as is_active
from {{ ref('stg_users') }} as u
cross join weeks as w
left join {{ ref('int_user_weekly_activity') }} as a
    on a.user_id = u.user_id and a.week_number = w.week_number
where u.signup_ts + to_days(cast((w.week_number + 1) * 7 as integer)) <= {{ data_end }}

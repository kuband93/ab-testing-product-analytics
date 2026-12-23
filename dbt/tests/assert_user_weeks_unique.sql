-- Each user appears at most once per week in fct_user_weeks.
select user_id, week_number, count(*) as n
from {{ ref('fct_user_weeks') }}
group by 1, 2
having count(*) > 1

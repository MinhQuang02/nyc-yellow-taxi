with periods as (
    select
        clock_hour,
        case
            when clock_hour < 5 then 1
            when clock_hour < 7 then 2
            when clock_hour < 10 then 3
            when clock_hour < 16 then 4
            when clock_hour < 20 then 5
            else 6
        end::smallint as period_sort
    from range(24) as hours(clock_hour)
)

select
    clock_hour::smallint as time_key,
    format('{:02d}:00–{:02d}:59', clock_hour, clock_hour) as hour_label,
    case period_sort
        when 1 then 'Đêm khuya'
        when 2 then 'Sáng sớm'
        when 3 then 'Cao điểm sáng'
        when 4 then 'Trưa'
        when 5 then 'Cao điểm chiều'
        when 6 then 'Tối'
    end as period_of_day,
    period_sort
from periods

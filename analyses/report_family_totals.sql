-- Rebuilds the first line of jobscout's market report ("1857 open AI jobs, 414 open data
-- jobs and 406 open cloud jobs (of 10087 total)") with one GROUP BY ROLLUP: a row per
-- role family plus a grand-total row.
--
--     dbt show --select report_family_totals
--
-- The report does not print the Unclassified count (postings that match no role), so
-- that row has no report number to match.

with report_2026_11_26 (role_family, open_postings) as (

    values
        ('AI',                 1857),
        ('Data',                414),
        ('Cloud',               406),
        ('All open postings', 10087)

),

by_family as (

    select
        coalesce(roles.role_family, 'All open postings')  as role_family,
        grouping(roles.role_family)                       as is_total,
        min(roles.family_order)                           as family_order,
        count(*)                                          as open_postings

    from {{ ref('fct_postings') }} as postings
    inner join {{ ref('dim_role') }} as roles using (role_key)
    group by rollup (roles.role_family)

)

select
    by_family.role_family,
    by_family.open_postings,
    report.open_postings                          as report_open_postings,
    by_family.open_postings = report.open_postings  as matches_report

from by_family
left join report_2026_11_26 as report using (role_family)
order by by_family.is_total, by_family.family_order nulls last

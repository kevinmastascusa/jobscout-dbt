-- Rebuilds the "Roles" table of jobscout's market report from the star schema and lines
-- it up with the numbers published in jobscout's out/market-2026-11-26.md.
--
--     dbt show --select report_roles_reconciliation --limit 20
--
-- Rounding follows the report: Python's round() sends halves to the even neighbour, so
-- this uses round_even(). The report numbers belong to the 2026-11-26 crawl; after a new
-- crawl, matches_report = false marks what changed since then.

with report_2026_11_26 (role_name, open_jobs, remote_pct, median_salary_usd, salary_n) as (

    values
        ('Forward Deployed / Solutions',          786, 32, 212000, 183),
        ('Security / Safety / Risk / Governance', 560, 37, 243900, 229),
        ('Inference / GPU / Infra',                90, 16, 255000,  51),
        ('Research / Scientist',                  144, 17, 300000,  45),
        ('AI / LLM Engineer',                     360, 39, 237500, 117),
        ('Analytics Engineering',                  29, 48, 194850,  12),
        ('BI / Data Warehouse',                    14, 43, 146294,   5),
        ('ETL / Data Integration',                  2,  0,   null,   0),
        ('Data Engineering',                      195, 46, 212500,  64),
        ('Data Governance / Quality',              21, 38, 106534,   4),
        ('Data Scientist',                        133, 41, 234250,  44),
        ('Data Analyst / Analytics',              104, 49, 166195,  28),
        ('Cloud / Infrastructure',                427, 35, 223925, 194)

),

postings_by_role as (

    select
        roles.family_order,
        roles.match_order,
        roles.role_family,
        roles.role_name,
        count(*)                                                                  as open_jobs,
        round_even(100 * count(*) filter (where postings.is_remote) / count(*), 0)  as remote_pct,
        round_even(median(postings.salary_mid_usd), 0)                            as median_salary_usd,
        count(postings.salary_mid_usd)                                            as salary_n

    from {{ ref('fct_postings') }} as postings
    inner join {{ ref('dim_role') }} as roles using (role_key)
    where roles.role_family <> 'Unclassified'
    group by all

)

select
    postings_by_role.role_family,
    postings_by_role.role_name,
    postings_by_role.open_jobs,
    report.open_jobs                    as report_open_jobs,
    postings_by_role.remote_pct,
    report.remote_pct                   as report_remote_pct,
    postings_by_role.median_salary_usd,
    report.median_salary_usd            as report_median_salary_usd,
    postings_by_role.salary_n,
    report.salary_n                     as report_salary_n,
    postings_by_role.open_jobs = report.open_jobs
        and postings_by_role.remote_pct = report.remote_pct
        and postings_by_role.median_salary_usd is not distinct from report.median_salary_usd
        and postings_by_role.salary_n = report.salary_n
                                        as matches_report

from postings_by_role
left join report_2026_11_26 as report using (role_name)
order by postings_by_role.family_order, postings_by_role.match_order

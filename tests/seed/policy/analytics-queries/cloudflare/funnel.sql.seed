SELECT
  toStartOfDay(timestamp) AS day_utc,
  sumIf(_sample_interval, blob1 = 'tool_view') AS tool_view,
  sumIf(_sample_interval, blob1 = 'job_start') AS job_start,
  sumIf(_sample_interval, blob1 = 'job_done') AS job_done,
  sumIf(_sample_interval, blob1 = 'upsell_shown') AS upsell_shown,
  sumIf(_sample_interval, blob1 = 'upsell_clicked') AS upsell_clicked,
  sumIf(_sample_interval, blob1 = 'pro_click') AS pro_click
FROM {{dataset}}
WHERE timestamp > now() - INTERVAL '{{days}}' DAY
  AND blob1 IN ('tool_view', 'job_start', 'job_done', 'upsell_shown', 'upsell_clicked', 'pro_click')
GROUP BY day_utc
ORDER BY day_utc
FORMAT JSON

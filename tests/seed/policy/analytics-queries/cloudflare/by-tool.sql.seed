SELECT
  blob2 AS tool,
  sumIf(_sample_interval, blob1 = 'job_done') AS job_done,
  sumIf(_sample_interval, blob1 = 'job_error') AS job_error
FROM {{dataset}}
WHERE timestamp > now() - INTERVAL '{{days}}' DAY
  AND blob1 IN ('job_done', 'job_error')
GROUP BY tool
ORDER BY job_done DESC, tool
FORMAT JSON

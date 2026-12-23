SELECT
  blob2 AS tool,
  blob3 AS limit_type,
  SUM(_sample_interval) AS limit_hit
FROM {{dataset}}
WHERE timestamp > now() - INTERVAL '{{days}}' DAY
  AND blob1 = 'limit_hit'
GROUP BY tool, limit_type
ORDER BY limit_hit DESC, tool, limit_type
FORMAT JSON

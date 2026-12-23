SELECT
  blob3 AS lang,
  SUM(_sample_interval) AS tool_view
FROM {{dataset}}
WHERE timestamp > now() - INTERVAL '{{days}}' DAY
  AND blob1 = 'tool_view'
GROUP BY lang
ORDER BY tool_view DESC, lang
FORMAT JSON

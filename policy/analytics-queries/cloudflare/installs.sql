SELECT
  blob2 AS platform,
  SUM(_sample_interval) AS pwa_install
FROM {{dataset}}
WHERE timestamp > now() - INTERVAL '{{days}}' DAY
  AND blob1 = 'pwa_install'
GROUP BY platform
ORDER BY pwa_install DESC, platform
FORMAT JSON

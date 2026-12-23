SELECT
  blob3 AS reason,
  sumIf(_sample_interval, blob1 = 'upsell_shown') AS upsell_shown,
  sumIf(_sample_interval, blob1 = 'upsell_clicked') AS upsell_clicked,
  sumIf(_sample_interval, blob1 = 'upsell_clicked' AND blob4 = 'pass') AS clicked_pass,
  sumIf(_sample_interval, blob1 = 'upsell_clicked' AND blob4 = 'pro') AS clicked_pro
FROM {{dataset}}
WHERE timestamp > now() - INTERVAL '{{days}}' DAY
  AND blob1 IN ('upsell_shown', 'upsell_clicked')
GROUP BY reason
ORDER BY upsell_shown DESC, reason
FORMAT JSON

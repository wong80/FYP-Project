ALTER TABLE forecasts ADD COLUMN IF NOT EXISTS delay_hours integer;
ALTER TABLE forecasts ADD COLUMN IF NOT EXISTS reason text;

DROP VIEW IF EXISTS actual_vs_forecast;
CREATE VIEW actual_vs_forecast AS
SELECT f.source,
       f.target_ts                                                 AS ts,
       r."activePowerT"                                            AS actual_kw,
       f.predicted_kw,
       f.role,
       f.model_version,
       r."activePowerT" - f.predicted_kw                           AS error_kw,
       CASE WHEN f.role = 'replay' THEN 'replay' ELSE 'live' END   AS kind,
       f.delay_hours,
       f.reason
FROM forecasts f
LEFT JOIN readings r ON r.source = f.source AND r.ts = f.target_ts
WHERE f.role IN ('champion', 'fallback', 'replay');

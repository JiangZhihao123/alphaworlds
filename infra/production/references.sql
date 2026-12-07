-- The exporting session holds this same snapshot until pg_dump finishes.
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
\if :{?snapshot}
SET TRANSACTION SNAPSHOT :'snapshot';
\endif
SELECT to_regclass('public.alembic_version') IS NOT NULL AS migrated \gset
\if :migrated
SELECT json_build_array(partition,key,checksum)
FROM (
 SELECT 'observations' AS partition,'assigned/' || id || '/observations.parquet' AS key,obs_hash AS checksum
 FROM worlds WHERE manifest IS NOT NULL OR obs_hash IS NOT NULL OR status IN ('ready','retired')
 UNION SELECT 'private','worlds/' || world_id || '/index.json',bundle_ref FROM private.world_truths
 UNION SELECT 'private','worlds/' || w.id || '/index.json',t.bundle_ref FROM worlds w
 LEFT JOIN private.world_truths t ON w.id=t.world_id WHERE w.status IN ('ready','retired')
 UNION SELECT 'predictors','sha256/' || predictor_hash || '.json',predictor_hash FROM submissions WHERE predictor_hash IS NOT NULL
 UNION SELECT 'private',report_ref,substring(report_ref from '/([a-f0-9]{64})\.json$') FROM private.evaluation_results WHERE report_ref IS NOT NULL
 UNION SELECT 'private','calibration/' || evidence_sha256 || '.json',evidence_sha256 FROM private.scoring_rules WHERE evidence_sha256 IS NOT NULL
 UNION SELECT 'private','calibration/' || (design->'scoring'->>'evidence_sha256') || '.json',design->'scoring'->>'evidence_sha256'
 FROM private.comparison_protocols WHERE design->'scoring'->>'evidence_sha256' IS NOT NULL
) refs;
\endif
COMMIT;

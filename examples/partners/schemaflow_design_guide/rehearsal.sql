-- Rehearsal only. Run in the disposable fixture database.
BEGIN;
SET LOCAL lock_timeout = '2s';
SET LOCAL statement_timeout = '10s';
LOCK TABLE core.dim_customer IN SHARE MODE;
LOCK TABLE ods.ods_customer_profile IN ACCESS EXCLUSIVE MODE;
CREATE TEMP TABLE original_count AS SELECT count(*) AS n FROM ods.ods_customer_profile;

DO $$
BEGIN
  IF EXISTS (SELECT customer_id FROM core.dim_customer WHERE is_current
             GROUP BY customer_id HAVING count(*) > 1) THEN
    RAISE EXCEPTION 'duplicate current rows';
  END IF;
  IF EXISTS (SELECT 1 FROM core.dim_customer WHERE length(loyalty_tier) > 20) THEN
    RAISE EXCEPTION 'tier exceeds 20 characters';
  END IF;
END $$;

-- This is a one-time addition. An existing column must stop the rehearsal.
ALTER TABLE ods.ods_customer_profile ADD COLUMN loyalty_tier varchar(20);

UPDATE ods.ods_customer_profile AS profile
SET loyalty_tier = source.loyalty_tier
FROM core.dim_customer AS source
WHERE source.customer_id = profile.customer_id AND source.is_current;

CREATE INDEX profile_loyalty_idx ON ods.ods_customer_profile (customer_id, loyalty_tier);

DO $$
BEGIN
  IF (SELECT count(*) FROM ods.ods_customer_profile) <> (SELECT n FROM original_count)
     OR EXISTS (
       SELECT 1 FROM ods.ods_customer_profile AS p
       LEFT JOIN core.dim_customer AS d ON d.customer_id = p.customer_id AND d.is_current
       WHERE p.loyalty_tier IS DISTINCT FROM d.loyalty_tier
     ) THEN
    RAISE EXCEPTION 'unexpected backfill';
  END IF;
  IF NOT EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'ods' AND table_name = 'ods_customer_profile'
      AND column_name = 'loyalty_tier' AND is_nullable = 'YES'
      AND data_type = 'character varying' AND character_maximum_length = 20
  ) OR NOT EXISTS (
    SELECT 1 FROM pg_index
    WHERE indrelid = 'ods.ods_customer_profile'::regclass
      AND indexrelid = 'ods.profile_loyalty_idx'::regclass
      AND indisvalid AND NOT indisunique AND indnkeyatts = 2
      AND pg_get_indexdef(indexrelid, 1, true) = 'customer_id'
      AND pg_get_indexdef(indexrelid, 2, true) = 'loyalty_tier'
  ) THEN
    RAISE EXCEPTION 'unexpected column or index';
  END IF;
END $$;

SELECT count(*) AS profiles, count(*) FILTER (WHERE loyalty_tier IS NULL) AS unmatched_or_null
FROM ods.ods_customer_profile;
SELECT customer_id, loyalty_tier FROM ods.ods_customer_profile ORDER BY customer_id;
ROLLBACK;

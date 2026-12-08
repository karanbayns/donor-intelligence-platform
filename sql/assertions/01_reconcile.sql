-- SQL assertions, part 1 of 4: staging and core reconcile (M1-10).
-- Each assertion counts the rows returned by a query that lists violations of one rule, so
-- zero rows means the rule holds. To see the failing rows, run the inner query on its own.
-- Every assertion in this file runs; the results are then printed, and the file stops with
-- error 50008 if at least one assertion failed. Run with scripts/run_assertions.sh.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
DECLARE @results TABLE (id char(3), rule_text varchar(200), failing_rows bigint);
DECLARE @n bigint;

-- A01. No staging or core table is empty. Any other assertion run against an empty table
-- returns zero rows and would pass, so this guard comes first.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT c.table_name
    FROM (
        SELECT 'stg.learning', COUNT_BIG(*) FROM stg.learning
        UNION ALL SELECT 'stg.validation', COUNT_BIG(*) FROM stg.validation
        UNION ALL SELECT 'stg.validation_targets', COUNT_BIG(*) FROM stg.validation_targets
        UNION ALL SELECT 'core.load_log', COUNT_BIG(*) FROM core.load_log
        UNION ALL SELECT 'core.donor', COUNT_BIG(*) FROM core.donor
        UNION ALL SELECT 'core.promotion', COUNT_BIG(*) FROM core.promotion
        UNION ALL SELECT 'core.donor_neighbourhood', COUNT_BIG(*) FROM core.donor_neighbourhood
        UNION ALL SELECT 'core.donor_lifestyle', COUNT_BIG(*) FROM core.donor_lifestyle
        UNION ALL SELECT 'core.donor_summary', COUNT_BIG(*) FROM core.donor_summary
        UNION ALL SELECT 'core.donor_target', COUNT_BIG(*) FROM core.donor_target
        UNION ALL SELECT 'core.donor_promotion', COUNT_BIG(*) FROM core.donor_promotion
        UNION ALL SELECT 'core.gift', COUNT_BIG(*) FROM core.gift
    ) AS c (table_name, row_count)
    WHERE c.row_count = 0
) AS failing;
INSERT @results VALUES ('A01', 'No staging or core table is empty', @n);

-- A02. Donor-level row counts match staging: one core.donor row per staging row in each
-- sample, and one row per donor in each table that holds one row per donor. core.add_donor
-- also writes a core.donor_summary row for each entered donor, so that count covers file
-- donors only.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT c.table_name, c.staging_rows, c.core_rows
    FROM (
        SELECT 'core.donor (learning)',
               (SELECT COUNT_BIG(*) FROM stg.learning),
               (SELECT COUNT_BIG(*) FROM core.donor WHERE sample = 'learning')
        UNION ALL
        SELECT 'core.donor (validation)',
               (SELECT COUNT_BIG(*) FROM stg.validation),
               (SELECT COUNT_BIG(*) FROM core.donor WHERE sample = 'validation')
        UNION ALL
        SELECT 'core.donor_neighbourhood',
               (SELECT COUNT_BIG(*) FROM stg.learning) + (SELECT COUNT_BIG(*) FROM stg.validation),
               (SELECT COUNT_BIG(*) FROM core.donor_neighbourhood)
        UNION ALL
        SELECT 'core.donor_lifestyle',
               (SELECT COUNT_BIG(*) FROM stg.learning) + (SELECT COUNT_BIG(*) FROM stg.validation),
               (SELECT COUNT_BIG(*) FROM core.donor_lifestyle)
        UNION ALL
        SELECT 'core.donor_summary',
               (SELECT COUNT_BIG(*) FROM stg.learning) + (SELECT COUNT_BIG(*) FROM stg.validation),
               (SELECT COUNT_BIG(*) FROM core.donor_summary AS s
                JOIN core.donor AS d ON d.controln = s.controln
                WHERE d.sample <> 'entered')
    ) AS c (table_name, staging_rows, core_rows)
    WHERE c.staging_rows <> c.core_rows
) AS failing;
INSERT @results VALUES ('A02', 'Donor-level row counts match staging', @n);

-- A03. Target row counts match staging in each sample: learning targets come from
-- stg.learning, and validation targets from stg.validation_targets.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT c.sample, c.staging_rows, c.core_rows
    FROM (
        SELECT 'learning',
               (SELECT COUNT_BIG(*) FROM stg.learning),
               (SELECT COUNT_BIG(*) FROM core.donor_target AS t
                JOIN core.donor AS d ON d.controln = t.controln
                WHERE d.sample = 'learning')
        UNION ALL
        SELECT 'validation',
               (SELECT COUNT_BIG(*) FROM stg.validation_targets),
               (SELECT COUNT_BIG(*) FROM core.donor_target AS t
                JOIN core.donor AS d ON d.controln = t.controln
                WHERE d.sample = 'validation')
    ) AS c (sample, staging_rows, core_rows)
    WHERE c.staging_rows <> c.core_rows
) AS failing;
INSERT @results VALUES ('A03', 'Target row counts match staging in each sample', @n);

-- A04. For each promotion code, core.donor_promotion has one row per non-blank ADATE_n value
-- in staging. Suffix n maps to a code as in the data dictionary (ADATE_2 is 97NK). Blank
-- means NULL or spaces only, the same definition that the load procedure uses.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT COALESCE(s.promotion_code, c.promotion_code) AS promotion_code,
           s.staging_rows, c.core_rows
    FROM (
        SELECT v.promotion_code, COUNT_BIG(*) AS staging_rows
        FROM (
            SELECT x.[ADATE_2], x.[ADATE_3], x.[ADATE_4], x.[ADATE_5], x.[ADATE_6], x.[ADATE_7],
                   x.[ADATE_8], x.[ADATE_9], x.[ADATE_10], x.[ADATE_11], x.[ADATE_12], x.[ADATE_13],
                   x.[ADATE_14], x.[ADATE_15], x.[ADATE_16], x.[ADATE_17], x.[ADATE_18], x.[ADATE_19],
                   x.[ADATE_20], x.[ADATE_21], x.[ADATE_22], x.[ADATE_23], x.[ADATE_24]
            FROM stg.learning AS x
            UNION ALL
            SELECT x.[ADATE_2], x.[ADATE_3], x.[ADATE_4], x.[ADATE_5], x.[ADATE_6], x.[ADATE_7],
                   x.[ADATE_8], x.[ADATE_9], x.[ADATE_10], x.[ADATE_11], x.[ADATE_12], x.[ADATE_13],
                   x.[ADATE_14], x.[ADATE_15], x.[ADATE_16], x.[ADATE_17], x.[ADATE_18], x.[ADATE_19],
                   x.[ADATE_20], x.[ADATE_21], x.[ADATE_22], x.[ADATE_23], x.[ADATE_24]
            FROM stg.validation AS x
        ) AS st
        CROSS APPLY (VALUES
            ('97NK', st.[ADATE_2]), ('96NK', st.[ADATE_3]), ('96TK', st.[ADATE_4]),
            ('96SK', st.[ADATE_5]), ('96LL', st.[ADATE_6]), ('96G1', st.[ADATE_7]),
            ('96GK', st.[ADATE_8]), ('96CC', st.[ADATE_9]), ('96WL', st.[ADATE_10]),
            ('96X1', st.[ADATE_11]), ('96XK', st.[ADATE_12]), ('95FS', st.[ADATE_13]),
            ('95NK', st.[ADATE_14]), ('95TK', st.[ADATE_15]), ('95LL', st.[ADATE_16]),
            ('95G1', st.[ADATE_17]), ('95GK', st.[ADATE_18]), ('95CC', st.[ADATE_19]),
            ('95WL', st.[ADATE_20]), ('95X1', st.[ADATE_21]), ('95XK', st.[ADATE_22]),
            ('94FS', st.[ADATE_23]), ('94NK', st.[ADATE_24])
        ) AS v (promotion_code, mail_value)
        WHERE NULLIF(TRIM(v.mail_value), '') IS NOT NULL
        GROUP BY v.promotion_code
    ) AS s
    FULL OUTER JOIN (
        SELECT promotion_code, COUNT_BIG(*) AS core_rows
        FROM core.donor_promotion
        GROUP BY promotion_code
    ) AS c ON c.promotion_code = s.promotion_code
    WHERE s.staging_rows IS NULL OR c.core_rows IS NULL OR s.staging_rows <> c.core_rows
) AS failing;
INSERT @results VALUES ('A04', 'Promotion rows per code match non-blank ADATE_n in staging', @n);

-- A05. For each promotion code, core.gift has one row per non-blank RDATE_n value in
-- staging. The gift history starts at suffix 3 (RDATE_3 is 96NK).
SELECT @n = COUNT_BIG(*) FROM (
    SELECT COALESCE(s.promotion_code, c.promotion_code) AS promotion_code,
           s.staging_rows, c.core_rows
    FROM (
        SELECT v.promotion_code, COUNT_BIG(*) AS staging_rows
        FROM (
            SELECT x.[RDATE_3], x.[RDATE_4], x.[RDATE_5], x.[RDATE_6], x.[RDATE_7], x.[RDATE_8],
                   x.[RDATE_9], x.[RDATE_10], x.[RDATE_11], x.[RDATE_12], x.[RDATE_13], x.[RDATE_14],
                   x.[RDATE_15], x.[RDATE_16], x.[RDATE_17], x.[RDATE_18], x.[RDATE_19], x.[RDATE_20],
                   x.[RDATE_21], x.[RDATE_22], x.[RDATE_23], x.[RDATE_24]
            FROM stg.learning AS x
            UNION ALL
            SELECT x.[RDATE_3], x.[RDATE_4], x.[RDATE_5], x.[RDATE_6], x.[RDATE_7], x.[RDATE_8],
                   x.[RDATE_9], x.[RDATE_10], x.[RDATE_11], x.[RDATE_12], x.[RDATE_13], x.[RDATE_14],
                   x.[RDATE_15], x.[RDATE_16], x.[RDATE_17], x.[RDATE_18], x.[RDATE_19], x.[RDATE_20],
                   x.[RDATE_21], x.[RDATE_22], x.[RDATE_23], x.[RDATE_24]
            FROM stg.validation AS x
        ) AS st
        CROSS APPLY (VALUES
            ('96NK', st.[RDATE_3]), ('96TK', st.[RDATE_4]), ('96SK', st.[RDATE_5]),
            ('96LL', st.[RDATE_6]), ('96G1', st.[RDATE_7]), ('96GK', st.[RDATE_8]),
            ('96CC', st.[RDATE_9]), ('96WL', st.[RDATE_10]), ('96X1', st.[RDATE_11]),
            ('96XK', st.[RDATE_12]), ('95FS', st.[RDATE_13]), ('95NK', st.[RDATE_14]),
            ('95TK', st.[RDATE_15]), ('95LL', st.[RDATE_16]), ('95G1', st.[RDATE_17]),
            ('95GK', st.[RDATE_18]), ('95CC', st.[RDATE_19]), ('95WL', st.[RDATE_20]),
            ('95X1', st.[RDATE_21]), ('95XK', st.[RDATE_22]), ('94FS', st.[RDATE_23]),
            ('94NK', st.[RDATE_24])
        ) AS v (promotion_code, gift_value)
        WHERE NULLIF(TRIM(v.gift_value), '') IS NOT NULL
        GROUP BY v.promotion_code
    ) AS s
    FULL OUTER JOIN (
        SELECT promotion_code, COUNT_BIG(*) AS core_rows
        FROM core.gift
        GROUP BY promotion_code
    ) AS c ON c.promotion_code = s.promotion_code
    WHERE s.staging_rows IS NULL OR c.core_rows IS NULL OR s.staging_rows <> c.core_rows
) AS failing;
INSERT @results VALUES ('A05', 'Gift rows per code match non-blank RDATE_n in staging', @n);

-- Report every result, then stop with an error if any assertion failed.
DECLARE @report varchar(8000), @message nvarchar(200);
SELECT @report = STRING_AGG(CONCAT(IIF(failing_rows = 0, 'PASS ', 'FAIL '), id, ' ', rule_text,
                                   IIF(failing_rows = 0, '', CONCAT(' (', failing_rows, ' failing rows)'))),
                            CHAR(10)) WITHIN GROUP (ORDER BY id)
FROM @results;
PRINT @report;
SELECT @n = COUNT_BIG(*) FROM @results WHERE failing_rows <> 0;
IF @n > 0
BEGIN
    SET @message = CONCAT(@n, ' assertion(s) failed in 01_reconcile.sql.');
    THROW 50008, @message, 1;
END;
PRINT 'All assertions in 01_reconcile.sql passed.';
GO

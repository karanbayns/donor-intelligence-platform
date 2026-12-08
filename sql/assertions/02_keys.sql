-- SQL assertions, part 2 of 4: keys and constraints in core (M1-10).
-- Each assertion counts the rows returned by a query that lists violations of one rule, so
-- zero rows means the rule holds. To see the failing rows, run the inner query on its own.
-- Every assertion in this file runs; the results are then printed, and the file stops with
-- error 50008 if at least one assertion failed. Run with scripts/run_assertions.sh.
-- While the constraints exist and are trusted, orphans (A06) and duplicates (A09) cannot
-- occur. A06 and A09 catch problems after a constraint is removed or disabled; A07 and A08
-- check that the constraints themselves are still in place.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
DECLARE @results TABLE (id char(3), rule_text varchar(200), failing_rows bigint);
DECLARE @n bigint;

-- A06. No orphan keys: every child row refers to a parent row that exists, in all eight
-- foreign key relationships.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT 'donor_neighbourhood to donor' AS relationship, CAST(x.controln AS varchar(20)) AS key_value
    FROM core.donor_neighbourhood AS x
    WHERE NOT EXISTS (SELECT 1 FROM core.donor AS d WHERE d.controln = x.controln)
    UNION ALL
    SELECT 'donor_lifestyle to donor', CAST(x.controln AS varchar(20))
    FROM core.donor_lifestyle AS x
    WHERE NOT EXISTS (SELECT 1 FROM core.donor AS d WHERE d.controln = x.controln)
    UNION ALL
    SELECT 'donor_summary to donor', CAST(x.controln AS varchar(20))
    FROM core.donor_summary AS x
    WHERE NOT EXISTS (SELECT 1 FROM core.donor AS d WHERE d.controln = x.controln)
    UNION ALL
    SELECT 'donor_target to donor', CAST(x.controln AS varchar(20))
    FROM core.donor_target AS x
    WHERE NOT EXISTS (SELECT 1 FROM core.donor AS d WHERE d.controln = x.controln)
    UNION ALL
    SELECT 'donor_promotion to donor', CAST(x.controln AS varchar(20))
    FROM core.donor_promotion AS x
    WHERE NOT EXISTS (SELECT 1 FROM core.donor AS d WHERE d.controln = x.controln)
    UNION ALL
    SELECT 'gift to donor', CAST(x.controln AS varchar(20))
    FROM core.gift AS x
    WHERE NOT EXISTS (SELECT 1 FROM core.donor AS d WHERE d.controln = x.controln)
    UNION ALL
    SELECT 'donor_promotion to promotion', CAST(x.promotion_code AS varchar(20))
    FROM core.donor_promotion AS x
    WHERE NOT EXISTS (SELECT 1 FROM core.promotion AS p WHERE p.promotion_code = x.promotion_code)
    UNION ALL
    SELECT 'gift to promotion', CAST(x.promotion_code AS varchar(20))
    FROM core.gift AS x
    WHERE NOT EXISTS (SELECT 1 FROM core.promotion AS p WHERE p.promotion_code = x.promotion_code)
) AS failing;
INSERT @results VALUES ('A06', 'No orphan keys in the eight foreign key relationships', @n);

-- A07. The eight foreign keys exist, are enabled, and are trusted. A constraint re-enabled
-- without WITH CHECK is marked not trusted: SQL Server has not verified the existing rows,
-- and the query optimizer stops relying on it. The second part catches any other foreign
-- key in core that is disabled or not trusted.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT e.constraint_name, fk.is_disabled, fk.is_not_trusted
    FROM (VALUES
        ('fk_donor_neighbourhood_donor'), ('fk_donor_lifestyle_donor'),
        ('fk_donor_summary_donor'), ('fk_donor_target_donor'),
        ('fk_donor_promotion_donor'), ('fk_gift_donor'),
        ('fk_donor_promotion_promotion'), ('fk_gift_promotion')
    ) AS e (constraint_name)
    LEFT JOIN sys.foreign_keys AS fk
        ON fk.name = e.constraint_name AND fk.schema_id = SCHEMA_ID(N'core')
    WHERE fk.object_id IS NULL OR fk.is_disabled = 1 OR fk.is_not_trusted = 1
    UNION
    SELECT fk.name, fk.is_disabled, fk.is_not_trusted
    FROM sys.foreign_keys AS fk
    WHERE fk.schema_id = SCHEMA_ID(N'core') AND (fk.is_disabled = 1 OR fk.is_not_trusted = 1)
) AS failing;
INSERT @results VALUES ('A07', 'All eight foreign keys exist, are enabled, and are trusted', @n);

-- A08. Every table in core has a primary key.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT t.name AS table_name
    FROM sys.tables AS t
    WHERE t.schema_id = SCHEMA_ID(N'core')
      AND NOT EXISTS (SELECT 1 FROM sys.key_constraints AS k
                      WHERE k.parent_object_id = t.object_id AND k.type = 'PK')
) AS failing;
INSERT @results VALUES ('A08', 'Every core table has a primary key', @n);

-- A09. No duplicate primary key values in the nine core tables. Each part lists the key
-- values that occur more than once.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT 'load_log' AS table_name, CAST(load_id AS varchar(30)) AS key_value
    FROM core.load_log GROUP BY load_id HAVING COUNT_BIG(*) > 1
    UNION ALL
    SELECT 'donor', CAST(controln AS varchar(30))
    FROM core.donor GROUP BY controln HAVING COUNT_BIG(*) > 1
    UNION ALL
    SELECT 'promotion', CAST(promotion_code AS varchar(30))
    FROM core.promotion GROUP BY promotion_code HAVING COUNT_BIG(*) > 1
    UNION ALL
    SELECT 'donor_neighbourhood', CAST(controln AS varchar(30))
    FROM core.donor_neighbourhood GROUP BY controln HAVING COUNT_BIG(*) > 1
    UNION ALL
    SELECT 'donor_lifestyle', CAST(controln AS varchar(30))
    FROM core.donor_lifestyle GROUP BY controln HAVING COUNT_BIG(*) > 1
    UNION ALL
    SELECT 'donor_summary', CAST(controln AS varchar(30))
    FROM core.donor_summary GROUP BY controln HAVING COUNT_BIG(*) > 1
    UNION ALL
    SELECT 'donor_target', CAST(controln AS varchar(30))
    FROM core.donor_target GROUP BY controln HAVING COUNT_BIG(*) > 1
    UNION ALL
    SELECT 'donor_promotion', CONCAT(controln, ' ', promotion_code)
    FROM core.donor_promotion GROUP BY controln, promotion_code HAVING COUNT_BIG(*) > 1
    UNION ALL
    SELECT 'gift', CONCAT(controln, ' ', promotion_code)
    FROM core.gift GROUP BY controln, promotion_code HAVING COUNT_BIG(*) > 1
) AS failing;
INSERT @results VALUES ('A09', 'No duplicate primary key values in the nine core tables', @n);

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
    SET @message = CONCAT(@n, ' assertion(s) failed in 02_keys.sql.');
    THROW 50008, @message, 1;
END;
PRINT 'All assertions in 02_keys.sql passed.';
GO

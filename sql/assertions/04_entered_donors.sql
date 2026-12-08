-- SQL assertions, part 4 of 4: donors entered through core.add_donor (M2).
-- Each assertion counts the rows returned by a query that lists violations of one rule, so
-- zero rows means the rule holds. To see the failing rows, run the inner query on its own.
-- A16 is a report, not a rule: it is printed with INFO and never fails the file.
-- Every assertion in this file runs; the results are then printed, and the file stops with
-- error 50008 if at least one assertion failed. Run with scripts/run_assertions.sh.
-- A rebuild removes every entered donor, so straight after a rebuild these assertions run
-- on no rows and pass; they matter once donors have been entered.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
DECLARE @results TABLE (id char(3), rule_text varchar(200), failing_rows bigint);
DECLARE @n bigint, @entered bigint, @matching bigint;

SELECT @entered = COUNT_BIG(*) FROM core.donor WHERE sample = 'entered';

-- A14. No entered donor appears in mart.training_labels or mart.donor_rfa_asof. Entered
-- donors have no targets and no 97NK mailing, so they must never reach model training or
-- evaluation. The views exclude them through their joins; this guards against later edits.
-- The sample is taken from core.donor rather than from the views.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT 'mart.training_labels' AS view_name, t.controln
    FROM mart.training_labels AS t
    JOIN core.donor AS d ON d.controln = t.controln
    WHERE d.sample = 'entered'
    UNION ALL
    SELECT 'mart.donor_rfa_asof', r.controln
    FROM mart.donor_rfa_asof AS r
    JOIN core.donor AS d ON d.controln = r.controln
    WHERE d.sample = 'entered'
) AS failing;
INSERT @results VALUES ('A14', 'No entered donor in mart.training_labels or mart.donor_rfa_asof', @n);

-- A15. Every entered donor's ZIP code is in core.zip_state, is active, and belongs to the
-- donor's state, as core.validate_new_donor requires. The ZIP code is optional, so donors
-- without one are not tested.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT d.controln, d.state, d.zip, z.state AS zip_state, z.is_active
    FROM core.donor AS d
    LEFT JOIN core.zip_state AS z ON z.zip_code = d.zip
    WHERE d.sample = 'entered'
      AND d.zip IS NOT NULL
      AND (z.zip_code IS NULL
           OR z.is_active = 0
           OR z.state <> d.state)
) AS failing;
INSERT @results VALUES ('A15', 'Every entered ZIP code is known, active, and in the donor''s state', @n);

-- A16 (report only). Entered donors that match another donor, from the files or entered, on
-- ZIP code (first 5 characters), birth date, and gender: the rule core.check_new_donor uses
-- to list possible duplicates. core.add_donor adds such a donor only when the duplicate is
-- confirmed, so a nonzero count is allowed. Donors without a ZIP code or birth date cannot
-- match under this rule.
SELECT @matching = COUNT_BIG(*)
FROM core.donor AS e
WHERE e.sample = 'entered'
  AND e.zip IS NOT NULL
  AND e.birth_date IS NOT NULL
  AND EXISTS (SELECT 1
              FROM core.donor AS o
              WHERE o.controln <> e.controln
                AND LEFT(o.zip, 5) = LEFT(e.zip, 5)
                AND o.birth_date = e.birth_date
                AND o.gender = e.gender);

-- Report every result, then stop with an error if any assertion failed.
DECLARE @report varchar(8000), @message nvarchar(200);
SELECT @report = STRING_AGG(CONCAT(IIF(failing_rows = 0, 'PASS ', 'FAIL '), id, ' ', rule_text,
                                   IIF(failing_rows = 0, '', CONCAT(' (', failing_rows, ' failing rows)'))),
                            CHAR(10)) WITHIN GROUP (ORDER BY id)
FROM @results;
PRINT @report;
PRINT CONCAT('INFO A16 ', @matching, ' of ', @entered,
             ' entered donors match another donor on ZIP code, birth date, and gender');
SELECT @n = COUNT_BIG(*) FROM @results WHERE failing_rows <> 0;
IF @n > 0
BEGIN
    SET @message = CONCAT(@n, ' assertion(s) failed in 04_entered_donors.sql.');
    THROW 50008, @message, 1;
END;
PRINT 'All assertions in 04_entered_donors.sql passed.';
GO

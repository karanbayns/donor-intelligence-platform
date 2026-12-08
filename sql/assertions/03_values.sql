-- SQL assertions, part 3 of 4: value rules for targets and amounts in core (M1-10).
-- Each assertion counts the rows returned by a query that lists violations of one rule, so
-- zero rows means the rule holds. To see the failing rows, run the inner query on its own.
-- Every assertion in this file runs; the results are then printed, and the file stops with
-- error 50008 if at least one assertion failed. Run with scripts/run_assertions.sh.
-- The rules were confirmed in the raw files during M1-10. The table CHECK constraints test
-- one column at a time and allow 0, so they cannot enforce these rules.
-- Comparisons with NULL are UNKNOWN, and WHERE drops UNKNOWN rows, so each query tests for
-- NULL explicitly; otherwise a row with a NULL value would pass unnoticed.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
DECLARE @results TABLE (id char(3), rule_text varchar(200), failing_rows bigint);
DECLARE @n bigint;

-- A10. target_b is 0 or 1. The sample column shows where a failing row comes from; A03
-- shows that both samples have target rows.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT d.sample, t.controln, t.target_b
    FROM core.donor_target AS t
    LEFT JOIN core.donor AS d ON d.controln = t.controln
    WHERE t.target_b IS NULL OR t.target_b NOT IN (0, 1)
) AS failing;
INSERT @results VALUES ('A10', 'target_b is 0 or 1', @n);

-- A11. target_d is greater than 0 exactly when target_b is 1: a donor who responded gave
-- an amount, and a donor who did not respond gave nothing.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT d.sample, t.controln, t.target_b, t.target_d
    FROM core.donor_target AS t
    LEFT JOIN core.donor AS d ON d.controln = t.controln
    WHERE t.target_d IS NULL
       OR (t.target_b = 1 AND t.target_d <= 0)
       OR (t.target_b <> 1 AND t.target_d > 0)
) AS failing;
INSERT @results VALUES ('A11', 'target_d is greater than 0 exactly when target_b is 1', @n);

-- A12. Every gift amount is greater than 0. CHECK (gift_amount >= 0) on core.gift allows 0,
-- so this rule is stricter than the constraint.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT g.controln, g.promotion_code, g.gift_amount
    FROM core.gift AS g
    WHERE g.gift_amount IS NULL OR g.gift_amount <= 0
) AS failing;
INSERT @results VALUES ('A12', 'Every gift amount is greater than 0', @n);

-- A13. For every donor from the files, the minimum gift amount (MINRAMNT) is less than or
-- equal to the last gift amount (LASTGIFT), which is less than or equal to the maximum
-- (MAXRAMNT), and none of the three is missing. A minimum of 0 is allowed here; it is recorded
-- as an unresolved item in docs/data_profile.md. Entered donors (sample = 'entered') have no
-- gift history, so their three amounts are NULL by design and they are not tested.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT s.controln, s.min_gift_amount, s.last_gift_amount, s.max_gift_amount
    FROM core.donor_summary AS s
    JOIN core.donor AS d ON d.controln = s.controln
    WHERE d.sample <> 'entered'
      AND (s.min_gift_amount IS NULL
           OR s.last_gift_amount IS NULL
           OR s.max_gift_amount IS NULL
           OR s.min_gift_amount > s.last_gift_amount
           OR s.last_gift_amount > s.max_gift_amount)
) AS failing;
INSERT @results VALUES ('A13', 'Minimum <= last <= maximum gift amount, none missing (file donors)', @n);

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
    SET @message = CONCAT(@n, ' assertion(s) failed in 03_values.sql.');
    THROW 50008, @message, 1;
END;
PRINT 'All assertions in 03_values.sql passed.';
GO

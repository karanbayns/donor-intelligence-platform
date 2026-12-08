-- Checks for the mart views (M1-09). Runs every check, lists any failures with their expected
-- and actual values, and then stops with error 50007 if there was at least one failure.
-- Expected counts and totals were computed from the raw files (docs/indexes.md, M1-08).
-- A NULL result (for example, a sum over no rows) counts as a failure.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
DECLARE @failures TABLE (check_name varchar(200), expected varchar(40), actual varchar(40));
DECLARE @n bigint, @d decimal(38, 2);

-- mart.donor_profile also lists donors entered through core.add_donor (sample = 'entered'),
-- so its count covers file donors only. The other three views exclude entered donors through
-- their joins; sql/assertions/04_entered_donors.sql (A14) guards that.
SELECT @n = COUNT(*) FROM mart.donor_profile WHERE sample <> 'entered';
IF @n <> 191779 INSERT @failures VALUES ('donor_profile rows from the files', '191779', @n);
SELECT @n = COUNT(*) FROM mart.gift_history;
IF @n <> 557939 INSERT @failures VALUES ('gift_history rows', '557939', @n);
SELECT @n = COUNT(*) FROM mart.donor_rfa_asof;
IF @n <> 191779 INSERT @failures VALUES ('donor_rfa_asof rows', '191779', @n);
SELECT @n = COUNT(*) FROM mart.training_labels;
IF @n <> 191779 INSERT @failures VALUES ('training_labels rows', '191779', @n);

SELECT @n = COUNT(*) FROM mart.donor_rfa_asof WHERE sample = 'learning';
IF @n <> 95412 INSERT @failures VALUES ('donor_rfa_asof learning rows', '95412', @n);
SELECT @n = COUNT(*) FROM mart.donor_rfa_asof WHERE sample = 'validation';
IF @n <> 96367 INSERT @failures VALUES ('donor_rfa_asof validation rows', '96367', @n);
SELECT @n = COUNT(*) FROM mart.training_labels WHERE sample = 'learning';
IF @n <> 95412 INSERT @failures VALUES ('training_labels learning rows', '95412', @n);
SELECT @n = COUNT(*) FROM mart.training_labels WHERE sample = 'validation';
IF @n <> 96367 INSERT @failures VALUES ('training_labels validation rows', '96367', @n);

SELECT @n = COUNT(*) FROM mart.donor_rfa_asof WHERE gifts_total > 0;
IF @n <> 189128 INSERT @failures VALUES ('donors with gift history', '189128', @n);
SELECT @n = SUM(gifts_total) FROM mart.donor_rfa_asof;
IF @n IS NULL OR @n <> 557939 INSERT @failures VALUES ('sum of gifts_total', '557939', @n);
SELECT @d = SUM(amount_total) FROM mart.donor_rfa_asof;
IF @d IS NULL OR @d <> 7655453.83 INSERT @failures VALUES ('sum of amount_total', '7655453.83', @d);

-- Target exposure: only mart.training_labels may have target columns.
SELECT @n = COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'mart' AND COLUMN_NAME IN ('target_b', 'target_d') AND TABLE_NAME <> 'training_labels';
IF @n <> 0 INSERT @failures VALUES ('target columns outside training_labels', '0', @n);

-- Excluded summaries: none of these columns may appear in any mart view.
SELECT @n = COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS
WHERE TABLE_SCHEMA = 'mart'
  AND COLUMN_NAME IN ('ramntall', 'ngiftall', 'cardgift', 'avggift', 'numprom', 'cardprom');
IF @n <> 0 INSERT @failures VALUES ('excluded summary columns in mart', '0', @n);

-- Rules 1 and 2 are enforced inside mart.gift_history; these checks guard against later edits.
-- Rule 2: no gift on or after the point of prediction.
SELECT @n = COUNT(*) FROM mart.gift_history WHERE gift_date >= prediction_date;
IF @n <> 0 INSERT @failures VALUES ('gifts on or after the 97NK mailing month', '0', @n);

-- Rule 1: no gift from a promotion with suffix below 3.
SELECT @n = COUNT(*) FROM mart.gift_history AS h
JOIN core.promotion AS p ON p.promotion_code = h.promotion_code
WHERE p.field_suffix < 3;
IF @n <> 0 INSERT @failures VALUES ('gifts from promotions with suffix below 3', '0', @n);

SELECT @n = COUNT(*) FROM @failures;
IF @n > 0
BEGIN
    SELECT * FROM @failures;
    THROW 50007, 'One or more mart checks failed.', 1;
END;
PRINT 'All mart checks passed.';
GO

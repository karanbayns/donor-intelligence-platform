-- Test the permissions of agent_reader by trying each action (M1-11).
-- Run AS agent_reader (not sa) by scripts/create_agent_login.sh, so the connection itself
-- also shows that the login and its password work.
-- Each test runs one statement through sp_executesql inside TRY...CATCH, so that its error
-- is caught here and recorded instead of stopping the file. Expected errors:
--   229  a permission was denied on an object or schema (SELECT, INSERT, UPDATE, DELETE, EXECUTE)
--   262  a permission was denied in the database (CREATE TABLE)
-- Any other error number is recorded as a failure, so that it can be reviewed.
-- Safety: the write tests are written to affect zero rows, so if a permission were wrongly
-- granted, the test fails but changes nothing. The tests never run core.load_all, which
-- empties and reloads every core table; T10 tests EXECUTE on core with a harmless function,
-- and 02_check_permissions.sql confirms the DENY on core from the catalog.
-- Every test runs; the results are then printed, and the file stops with error 50009 if at
-- least one test failed.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
DECLARE @results TABLE (id char(3), test_text varchar(200), result varchar(100));
DECLARE @rows int;

-- T01 to T04. Reads through each mart view succeed and return a row. Only a count is kept,
-- so no record-level values are printed.
BEGIN TRY
    EXEC sp_executesql N'SELECT @rows = COUNT(*) FROM (SELECT TOP (1) 1 AS x FROM mart.donor_profile) AS t;',
         N'@rows int OUTPUT', @rows = @rows OUTPUT;
    INSERT @results VALUES ('T01', 'Read mart.donor_profile', IIF(@rows = 1, 'PASS', 'FAIL: no rows returned'));
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T01', 'Read mart.donor_profile', CONCAT('FAIL: error ', ERROR_NUMBER()));
END CATCH;

BEGIN TRY
    EXEC sp_executesql N'SELECT @rows = COUNT(*) FROM (SELECT TOP (1) 1 AS x FROM mart.gift_history) AS t;',
         N'@rows int OUTPUT', @rows = @rows OUTPUT;
    INSERT @results VALUES ('T02', 'Read mart.gift_history', IIF(@rows = 1, 'PASS', 'FAIL: no rows returned'));
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T02', 'Read mart.gift_history', CONCAT('FAIL: error ', ERROR_NUMBER()));
END CATCH;

BEGIN TRY
    EXEC sp_executesql N'SELECT @rows = COUNT(*) FROM (SELECT TOP (1) 1 AS x FROM mart.donor_rfa_asof) AS t;',
         N'@rows int OUTPUT', @rows = @rows OUTPUT;
    INSERT @results VALUES ('T03', 'Read mart.donor_rfa_asof', IIF(@rows = 1, 'PASS', 'FAIL: no rows returned'));
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T03', 'Read mart.donor_rfa_asof', CONCAT('FAIL: error ', ERROR_NUMBER()));
END CATCH;

BEGIN TRY
    EXEC sp_executesql N'SELECT @rows = COUNT(*) FROM (SELECT TOP (1) 1 AS x FROM mart.training_labels) AS t;',
         N'@rows int OUTPUT', @rows = @rows OUTPUT;
    INSERT @results VALUES ('T04', 'Read mart.training_labels', IIF(@rows = 1, 'PASS', 'FAIL: no rows returned'));
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T04', 'Read mart.training_labels', CONCAT('FAIL: error ', ERROR_NUMBER()));
END CATCH;

-- T05 and T06. Direct reads from stg and core fail with error 229.
BEGIN TRY
    EXEC sp_executesql N'DECLARE @c int; SELECT TOP (1) @c = 1 FROM stg.learning;';
    INSERT @results VALUES ('T05', 'Read stg.learning is denied', 'FAIL: the read succeeded');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T05', 'Read stg.learning is denied',
                            IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

BEGIN TRY
    EXEC sp_executesql N'DECLARE @c int; SELECT TOP (1) @c = 1 FROM core.donor;';
    INSERT @results VALUES ('T06', 'Read core.donor is denied', 'FAIL: the read succeeded');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T06', 'Read core.donor is denied',
                            IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

-- T07 to T09. Writes to core fail with error 229. Each statement affects zero rows.
BEGIN TRY
    EXEC sp_executesql N'INSERT INTO core.load_log (table_name, source_file, row_count)
                         SELECT ''permission test'', ''permission test'', 0 WHERE 1 = 0;';
    INSERT @results VALUES ('T07', 'Insert into core.load_log is denied', 'FAIL: the insert succeeded');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T07', 'Insert into core.load_log is denied',
                            IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

BEGIN TRY
    EXEC sp_executesql N'UPDATE core.donor SET sample = sample WHERE 1 = 0;';
    INSERT @results VALUES ('T08', 'Update core.donor is denied', 'FAIL: the update succeeded');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T08', 'Update core.donor is denied',
                            IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

BEGIN TRY
    EXEC sp_executesql N'DELETE FROM core.gift WHERE 1 = 0;';
    INSERT @results VALUES ('T09', 'Delete from core.gift is denied', 'FAIL: the delete succeeded');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T09', 'Delete from core.gift is denied',
                            IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

-- T10. EXECUTE on core fails with error 229. The function only converts a value, so the
-- test is harmless even if the permission were wrongly granted.
BEGIN TRY
    EXEC sp_executesql N'DECLARE @d date = core.yymm_to_date(''9701'');';
    INSERT @results VALUES ('T10', 'Execute core.yymm_to_date is denied', 'FAIL: the call succeeded');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T10', 'Execute core.yymm_to_date is denied',
                            IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

-- T11. Creating a table fails with error 262. If it were wrongly allowed, the table is
-- dropped at once and the test fails.
BEGIN TRY
    EXEC sp_executesql N'CREATE TABLE mart.agent_permission_test (x int); DROP TABLE mart.agent_permission_test;';
    INSERT @results VALUES ('T11', 'Create a table in mart is denied', 'FAIL: the table was created');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T11', 'Create a table in mart is denied',
                            IIF(ERROR_NUMBER() = 262, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

-- Report every result, then stop with an error if any test failed.
DECLARE @report varchar(8000), @message nvarchar(200), @failed int;
SELECT @report = STRING_AGG(CONCAT(IIF(result = 'PASS', 'PASS ', 'FAIL '), id, ' ', test_text,
                                   IIF(result = 'PASS', '', CONCAT(' (', result, ')'))),
                            CHAR(10)) WITHIN GROUP (ORDER BY id)
FROM @results;
PRINT @report;
SELECT @failed = COUNT(*) FROM @results WHERE result <> 'PASS';
IF @failed > 0
BEGIN
    SET @message = CONCAT(@failed, ' test(s) failed in 03_test_agent_reader.sql.');
    THROW 50009, @message, 1;
END;
PRINT 'All tests in 03_test_agent_reader.sql passed.';
GO

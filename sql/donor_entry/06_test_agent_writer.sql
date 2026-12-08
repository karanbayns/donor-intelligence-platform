-- Test agent_writer and the donor procedures by trying each action (M2). Run AS agent_writer
-- (not sa) by scripts/create_donor_entry.sh, so the connection also shows that the login
-- and its password work.
-- The tests that add donors run inside a transaction that is rolled back at the end, so they
-- leave no donor behind. Sequence values used by them are not returned: the next real donor
-- gets a later key. Results are kept in a table variable, which a rollback does not undo.
-- Expected errors: 229 permission denied; 50020 invalid donor; 50021 duplicate not confirmed.
-- Every test runs; the results are then printed, and the file stops with error 50014 if at
-- least one test failed.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
SET XACT_ABORT OFF;
DECLARE @results TABLE (id char(3), test_text varchar(200), result varchar(200));
DECLARE @preview TABLE (
    is_valid bit, problems nvarchar(2000), state varchar(2), gender varchar(1), zip varchar(5),
    birth_date date, age tinyint, ageflag varchar(1), homeownr varchar(1), income tinyint,
    possible_duplicate_count int, possible_duplicates varchar(300));
DECLARE @valid bit, @problems nvarchar(2000), @ageflag varchar(1), @duplicates varchar(300),
        @key int, @second_key int, @number int;

-- T01. A valid donor is accepted, and age is calculated from the birth date (flag I).
DELETE @preview;
INSERT @preview EXEC core.check_new_donor @state = 'or', @gender = 'f', @zip = '97201',
     @birth_year = 1971, @birth_month = 6, @homeownr = 'h', @income = 4;
SELECT @valid = NULL, @problems = NULL, @ageflag = NULL;
SELECT @valid = is_valid, @problems = problems, @ageflag = ageflag FROM @preview;
INSERT @results VALUES ('T01', 'A valid donor is accepted, with age inferred from the birth date',
    IIF(@valid = 1 AND @ageflag = 'I', 'PASS', LEFT(CONCAT('FAIL: ', ISNULL(@problems, 'no preview or ageflag not I')), 190)));

-- T02 to T06. Invalid donors are refused, each for its own reason.
DELETE @preview;
INSERT @preview EXEC core.check_new_donor @state = 'OR', @gender = 'F', @zip = '90210';
SET @valid = (SELECT is_valid FROM @preview);
INSERT @results VALUES ('T02', 'A ZIP code from another state is refused', IIF(@valid = 0, 'PASS', 'FAIL: accepted'));

DELETE @preview;
INSERT @preview EXEC core.check_new_donor @state = 'OR', @gender = 'F', @zip = '99999';
SET @valid = (SELECT is_valid FROM @preview);
INSERT @results VALUES ('T03', 'A ZIP code missing from the reference is refused', IIF(@valid = 0, 'PASS', 'FAIL: accepted'));

DELETE @preview;
INSERT @preview EXEC core.check_new_donor @state = 'MA', @gender = 'F', @zip = '01133';
SET @valid = (SELECT is_valid FROM @preview);
INSERT @results VALUES ('T04', 'An inactive ZIP code is refused', IIF(@valid = 0, 'PASS', 'FAIL: accepted'));

DELETE @preview;
INSERT @preview EXEC core.check_new_donor @state = 'OR', @gender = 'F', @birth_year = 1971,
     @birth_month = 6, @age = 30;
SET @valid = (SELECT is_valid FROM @preview);
INSERT @results VALUES ('T05', 'An age that does not match the birth date is refused', IIF(@valid = 0, 'PASS', 'FAIL: accepted'));

DELETE @preview;
INSERT @preview EXEC core.check_new_donor @state = 'OR', @gender = NULL;
SET @valid = (SELECT is_valid FROM @preview);
INSERT @results VALUES ('T06', 'A donor without a gender is refused', IIF(@valid = 0, 'PASS', 'FAIL: accepted'));

-- T07 to T11 add donors, inside a transaction that is rolled back below.
BEGIN TRANSACTION;

-- T07. A valid donor is added with a key from 200,001. The confirmation is given, in case a
-- file donor happens to share these values.
BEGIN TRY
    EXEC core.add_donor @state = 'OR', @gender = 'F', @zip = '97201', @birth_year = 1971,
         @birth_month = 6, @confirm_duplicates = 1, @new_controln = @key OUTPUT;
    INSERT @results VALUES ('T07', 'A valid donor is added with a key of 200001 or more',
        IIF(@key >= 200001, 'PASS', CONCAT('FAIL: key ', @key)));
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T07', 'A valid donor is added with a key of 200001 or more',
        CONCAT('FAIL: error ', ERROR_NUMBER(), ': ', LEFT(ERROR_MESSAGE(), 150)));
END CATCH;

-- T08. The preview of the same donor lists the donor just added as a possible duplicate.
DELETE @preview;
INSERT @preview EXEC core.check_new_donor @state = 'OR', @gender = 'F', @zip = '97201',
     @birth_year = 1971, @birth_month = 6;
SET @duplicates = (SELECT possible_duplicates FROM @preview);
INSERT @results VALUES ('T08', 'The preview lists the earlier donor as a possible duplicate',
    IIF(CONCAT(', ', @duplicates, ', ') LIKE CONCAT('%, ', @key, ', %'), 'PASS', 'FAIL: not listed'));

-- T09. Adding the same donor again without confirmation is refused (error 50021).
BEGIN TRY
    EXEC core.add_donor @state = 'OR', @gender = 'F', @zip = '97201', @birth_year = 1971,
         @birth_month = 6, @confirm_duplicates = 0, @new_controln = @second_key OUTPUT;
    INSERT @results VALUES ('T09', 'An unconfirmed duplicate is refused', 'FAIL: the donor was added');
END TRY
BEGIN CATCH
    SET @number = ERROR_NUMBER();
    INSERT @results VALUES ('T09', 'An unconfirmed duplicate is refused',
        IIF(@number = 50021, 'PASS', CONCAT('FAIL: error ', @number)));
END CATCH;

-- T10. With confirmation, the duplicate is added under a new key.
BEGIN TRY
    EXEC core.add_donor @state = 'OR', @gender = 'F', @zip = '97201', @birth_year = 1971,
         @birth_month = 6, @confirm_duplicates = 1, @new_controln = @second_key OUTPUT;
    INSERT @results VALUES ('T10', 'A confirmed duplicate is added under a new key',
        IIF(@second_key > @key, 'PASS', CONCAT('FAIL: key ', @second_key)));
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T10', 'A confirmed duplicate is added under a new key',
        CONCAT('FAIL: error ', ERROR_NUMBER(), ': ', LEFT(ERROR_MESSAGE(), 150)));
END CATCH;

-- T11. An invalid donor is refused by add_donor itself (error 50020), not only by the preview.
BEGIN TRY
    EXEC core.add_donor @state = 'OR', @gender = 'X', @new_controln = @second_key OUTPUT;
    INSERT @results VALUES ('T11', 'add_donor refuses an invalid donor', 'FAIL: the donor was added');
END TRY
BEGIN CATCH
    SET @number = ERROR_NUMBER();
    INSERT @results VALUES ('T11', 'add_donor refuses an invalid donor',
        IIF(@number = 50020, 'PASS', CONCAT('FAIL: error ', @number)));
END CATCH;

IF @@TRANCOUNT > 0 ROLLBACK TRANSACTION;

-- T12 to T15. Everything except the two procedures is denied (error 229). The INSERT affects
-- zero rows, so it changes nothing even if it were wrongly allowed.
BEGIN TRY
    EXEC sp_executesql N'DECLARE @c int; SELECT TOP (1) @c = 1 FROM core.donor;';
    INSERT @results VALUES ('T12', 'Read core.donor is denied', 'FAIL: the read succeeded');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T12', 'Read core.donor is denied',
        IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

BEGIN TRY
    EXEC sp_executesql N'DECLARE @c int; SELECT TOP (1) @c = 1 FROM mart.donor_profile;';
    INSERT @results VALUES ('T13', 'Read mart.donor_profile is denied', 'FAIL: the read succeeded');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T13', 'Read mart.donor_profile is denied',
        IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

BEGIN TRY
    EXEC sp_executesql N'INSERT INTO core.donor (controln, sample) SELECT 999999, ''entered'' WHERE 1 = 0;';
    INSERT @results VALUES ('T14', 'A direct insert into core.donor is denied', 'FAIL: the insert ran');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T14', 'A direct insert into core.donor is denied',
        IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
END CATCH;

BEGIN TRY
    EXEC sp_executesql N'DECLARE @s varchar(2), @g varchar(1), @z varchar(5), @b date, @a tinyint,
        @af varchar(1), @h varchar(1), @i tinyint, @p nvarchar(2000);
        EXEC core.validate_new_donor ''OR'', ''F'', NULL, NULL, NULL, NULL, NULL, NULL,
        @s OUTPUT, @g OUTPUT, @z OUTPUT, @b OUTPUT, @a OUTPUT, @af OUTPUT, @h OUTPUT, @i OUTPUT, @p OUTPUT;';
    INSERT @results VALUES ('T15', 'Executing other procedures is denied', 'FAIL: the procedure ran');
END TRY
BEGIN CATCH
    INSERT @results VALUES ('T15', 'Executing other procedures is denied',
        IIF(ERROR_NUMBER() = 229, 'PASS', CONCAT('FAIL: error ', ERROR_NUMBER())));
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
    SET @message = CONCAT(@failed, ' test(s) failed in 06_test_agent_writer.sql.');
    THROW 50014, @message, 1;
END;
PRINT 'All tests in 06_test_agent_writer.sql passed.';
GO

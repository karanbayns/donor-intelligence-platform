-- Procedures for adding donors through the agent (M2, docs/decisions.md D7). Run as sa by
-- scripts/create_donor_entry.sh. CREATE OR ALTER keeps existing permissions, so running
-- this again is safe.
--
--   core.validate_new_donor  checks and normalizes the fields; used by the two below only
--   core.check_new_donor     returns a preview and any possible duplicates; changes nothing
--   core.add_donor           checks again and inserts the donor in one transaction
--
-- agent_writer may execute only check_new_donor and add_donor. The procedures read and write
-- core tables through ownership chaining: they and the tables have the same owner (dbo), so
-- SQL Server checks only the permission to execute the procedure.
--
-- Rules: state and gender are required. ZIP code, birth year and month, age, home owner,
-- and income are optional. A ZIP code must be 5 digits, exist in core.zip_state, be active,
-- and belong to the given state. Age is calculated from the birth date when one is given;
-- if an age is also given, it must match. Errors: 50020 invalid donor; 50021 possible
-- duplicate not confirmed.
USE [donor_intelligence];
GO

CREATE OR ALTER PROCEDURE [core].[validate_new_donor]
    @state varchar(10),
    @gender varchar(10),
    @zip varchar(20) = NULL,
    @birth_year int = NULL,
    @birth_month int = NULL,
    @age int = NULL,
    @homeownr varchar(10) = NULL,
    @income int = NULL,
    @out_state varchar(2) OUTPUT,
    @out_gender varchar(1) OUTPUT,
    @out_zip varchar(5) OUTPUT,
    @out_birth_date date OUTPUT,
    @out_age tinyint OUTPUT,
    @out_ageflag varchar(1) OUTPUT,
    @out_homeownr varchar(1) OUTPUT,
    @out_income tinyint OUTPUT,
    @problems nvarchar(2000) OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @p TABLE (n int IDENTITY(1, 1), problem nvarchar(300));
    DECLARE @today date = CAST(SYSDATETIME() AS date);

    -- Inputs are read into wide local variables first, so that a long value is reported
    -- as invalid instead of being silently cut to fit an output parameter.
    DECLARE @s varchar(10) = UPPER(NULLIF(TRIM(@state), '')),
            @g varchar(10) = UPPER(NULLIF(TRIM(@gender), '')),
            @z varchar(20) = NULLIF(TRIM(@zip), ''),
            @h varchar(10) = UPPER(NULLIF(TRIM(@homeownr), ''));

    -- State: required, and a code that appears in the ZIP reference.
    IF @s IS NULL
        INSERT @p VALUES (N'State is required.');
    ELSE IF NOT EXISTS (SELECT 1 FROM [core].[zip_state] WHERE [state] = @s)
        INSERT @p VALUES (CONCAT(N'State ', @s, N' is not a known state code.'));

    -- Gender: required; the codes used in the data dictionary.
    IF @g IS NULL
        INSERT @p VALUES (N'Gender is required.');
    ELSE IF @g NOT IN ('M', 'F', 'U', 'J')
        INSERT @p VALUES (N'Gender must be M, F, U, or J.');

    -- ZIP code: optional; 5 digits, in the reference, active, and in the given state.
    DECLARE @zip_state char(2), @zip_active bit;
    IF @z IS NOT NULL
    BEGIN
        IF @z NOT LIKE '[0-9][0-9][0-9][0-9][0-9]'
            INSERT @p VALUES (N'ZIP code must be exactly 5 digits.');
        ELSE
        BEGIN
            SELECT @zip_state = [state], @zip_active = [is_active]
            FROM [core].[zip_state] WHERE [zip_code] = @z;
            IF @zip_state IS NULL
                INSERT @p VALUES (CONCAT(N'ZIP code ', @z, N' is not in the ZIP reference.'));
            ELSE IF @zip_active = 0
                INSERT @p VALUES (CONCAT(N'ZIP code ', @z, N' is retired (inactive in the ZIP reference).'));
            ELSE IF @s IS NOT NULL AND @zip_state <> @s
                INSERT @p VALUES (CONCAT(N'ZIP code ', @z, N' belongs to ', @zip_state, N', not ', @s, N'.'));
        END;
    END;

    -- Birth date: optional; year and month together, stored as the first day of the month.
    -- Because the day is unknown, a donor born in the current month may be either of two
    -- ages: @age_low and @age_high.
    DECLARE @birth date, @age_low int, @age_high int;
    IF (@birth_year IS NULL AND @birth_month IS NOT NULL) OR (@birth_year IS NOT NULL AND @birth_month IS NULL)
        INSERT @p VALUES (N'Give both the birth year and the birth month, or neither.');
    ELSE IF @birth_year IS NOT NULL
    BEGIN
        IF @birth_month NOT BETWEEN 1 AND 12
            INSERT @p VALUES (N'Birth month must be 1 to 12.');
        ELSE IF @birth_year NOT BETWEEN YEAR(@today) - 120 AND YEAR(@today)
            INSERT @p VALUES (CONCAT(N'Birth year must be from ', YEAR(@today) - 120, N' to ', YEAR(@today), N'.'));
        ELSE IF DATEFROMPARTS(@birth_year, @birth_month, 1) > DATEFROMPARTS(YEAR(@today), MONTH(@today), 1)
            INSERT @p VALUES (N'Birth date cannot be in the future.');
        ELSE
        BEGIN
            SET @birth = DATEFROMPARTS(@birth_year, @birth_month, 1);
            SET @age_high = YEAR(@today) - @birth_year - IIF(MONTH(@today) < @birth_month, 1, 0);
            SET @age_low = IIF(MONTH(@today) = @birth_month, @age_high - 1, @age_high);
            IF @age_high < 1
                INSERT @p VALUES (N'A donor must be at least 1 year old.');
        END;
    END;

    -- Age: optional, 1 to 120, and consistent with the birth date if both are given.
    IF @age IS NOT NULL AND @age NOT BETWEEN 1 AND 120
        INSERT @p VALUES (N'Age must be 1 to 120.');
    ELSE IF @age IS NOT NULL AND @birth IS NOT NULL AND @age NOT BETWEEN @age_low AND @age_high
        INSERT @p VALUES (CONCAT(N'Age ', @age, N' does not match the birth date ',
                                 CONVERT(char(7), @birth, 120), N': expected ',
                                 IIF(@age_low = @age_high, CAST(@age_high AS nvarchar(3)),
                                     CONCAT(@age_low, N' or ', @age_high)), N'.'));

    -- Home owner and income: optional; the codes used in the data dictionary.
    IF @h IS NOT NULL AND @h NOT IN ('H', 'U')
        INSERT @p VALUES (N'Home owner must be H or U.');
    IF @income IS NOT NULL AND @income NOT BETWEEN 1 AND 7
        INSERT @p VALUES (N'Income must be 1 to 7.');

    SET @problems = (SELECT STRING_AGG(problem, N' ') WITHIN GROUP (ORDER BY n) FROM @p);
    IF @problems IS NULL
    BEGIN
        SET @out_state = @s;
        SET @out_gender = @g;
        SET @out_zip = @z;
        SET @out_birth_date = @birth;
        -- An entered age is kept; otherwise the age is calculated from the birth date,
        -- taking the lower of the two possible ages in the birth month.
        SET @out_age = COALESCE(@age, @age_low);
        -- As in the data dictionary: E = exact (entered), I = inferred from the birth date.
        SET @out_ageflag = CASE WHEN @age IS NOT NULL THEN 'E' WHEN @birth IS NOT NULL THEN 'I' END;
        SET @out_homeownr = @h;
        SET @out_income = @income;
    END;
END;
GO

CREATE OR ALTER PROCEDURE [core].[check_new_donor]
    @state varchar(10),
    @gender varchar(10),
    @zip varchar(20) = NULL,
    @birth_year int = NULL,
    @birth_month int = NULL,
    @age int = NULL,
    @homeownr varchar(10) = NULL,
    @income int = NULL
AS
BEGIN
    -- Returns one row: whether the donor is valid, any problems, the values that would be
    -- stored, and any possible duplicates. Changes nothing.
    SET NOCOUNT ON;
    DECLARE @s varchar(2), @g varchar(1), @z varchar(5), @b date, @a tinyint, @af varchar(1),
            @h varchar(1), @i tinyint, @problems nvarchar(2000);
    EXEC [core].[validate_new_donor] @state, @gender, @zip, @birth_year, @birth_month, @age,
         @homeownr, @income, @s OUTPUT, @g OUTPUT, @z OUTPUT, @b OUTPUT, @a OUTPUT, @af OUTPUT,
         @h OUTPUT, @i OUTPUT, @problems OUTPUT;

    -- A possible duplicate has the same ZIP code (first 5 characters, because some file
    -- donors' codes end with a hyphen), birth month and year, and gender. Without both a
    -- ZIP code and a birth date, there is not enough to compare.
    DECLARE @duplicate_count int = 0, @duplicates varchar(300);
    IF @problems IS NULL AND @z IS NOT NULL AND @b IS NOT NULL
    BEGIN
        SELECT @duplicate_count = COUNT(*) FROM [core].[donor]
        WHERE LEFT([zip], 5) = @z AND [birth_date] = @b AND [gender] = @g;
        SELECT @duplicates = STRING_AGG(CAST([controln] AS varchar(12)), ', ') WITHIN GROUP (ORDER BY [controln])
        FROM (SELECT TOP (20) [controln] FROM [core].[donor]
              WHERE LEFT([zip], 5) = @z AND [birth_date] = @b AND [gender] = @g
              ORDER BY [controln]) AS d;
    END;

    SELECT CAST(IIF(@problems IS NULL, 1, 0) AS bit) AS is_valid,
           @problems AS problems,
           @s AS state, @g AS gender, @z AS zip, @b AS birth_date, @a AS age, @af AS ageflag,
           @h AS homeownr, @i AS income,
           @duplicate_count AS possible_duplicate_count,
           @duplicates AS possible_duplicates;
END;
GO

CREATE OR ALTER PROCEDURE [core].[add_donor]
    @state varchar(10),
    @gender varchar(10),
    @zip varchar(20) = NULL,
    @birth_year int = NULL,
    @birth_month int = NULL,
    @age int = NULL,
    @homeownr varchar(10) = NULL,
    @income int = NULL,
    @confirm_duplicates bit = 0,
    @new_controln int = NULL OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    DECLARE @s varchar(2), @g varchar(1), @z varchar(5), @b date, @a tinyint, @af varchar(1),
            @h varchar(1), @i tinyint, @problems nvarchar(2000), @message nvarchar(2048);
    EXEC [core].[validate_new_donor] @state, @gender, @zip, @birth_year, @birth_month, @age,
         @homeownr, @income, @s OUTPUT, @g OUTPUT, @z OUTPUT, @b OUTPUT, @a OUTPUT, @af OUTPUT,
         @h OUTPUT, @i OUTPUT, @problems OUTPUT;
    IF @problems IS NOT NULL
    BEGIN
        SET @message = LEFT(CONCAT(N'Invalid donor: ', @problems), 2048);
        THROW 50020, @message, 1;
    END;

    -- Start a transaction only if the caller has not; inside a caller's transaction, the
    -- caller decides whether to commit or roll back.
    DECLARE @own_transaction bit = IIF(@@TRANCOUNT = 0, 1, 0);
    IF @own_transaction = 1 BEGIN TRANSACTION;
    BEGIN TRY
        -- UPDLOCK and HOLDLOCK keep the rows that this check read locked until the
        -- transaction ends, so two people adding the same donor at the same moment cannot
        -- both pass the check.
        DECLARE @duplicate_count int = 0, @duplicates varchar(300);
        IF @z IS NOT NULL AND @b IS NOT NULL
        BEGIN
            SELECT @duplicate_count = COUNT(*) FROM [core].[donor] WITH (UPDLOCK, HOLDLOCK)
            WHERE LEFT([zip], 5) = @z AND [birth_date] = @b AND [gender] = @g;
            SELECT @duplicates = STRING_AGG(CAST([controln] AS varchar(12)), ', ') WITHIN GROUP (ORDER BY [controln])
            FROM (SELECT TOP (20) [controln] FROM [core].[donor]
                  WHERE LEFT([zip], 5) = @z AND [birth_date] = @b AND [gender] = @g
                  ORDER BY [controln]) AS d;
        END;
        IF @duplicate_count > 0 AND @confirm_duplicates = 0
        BEGIN
            SET @message = CONCAT(N'Possible duplicate of donor key(s) ', @duplicates,
                                  N'. Confirm to add the donor anyway.');
            THROW 50021, @message, 1;
        END;

        SET @new_controln = NEXT VALUE FOR [core].[entered_donor_key];
        INSERT INTO [core].[donor]
            ([controln], [sample], [state], [zip], [gender], [birth_date], [age], [ageflag], [homeownr], [income])
        VALUES (@new_controln, 'entered', @s, @z, @g, @b, @a, @af, @h, @i);
        -- An empty summary row, so that the donor appears in mart.donor_profile.
        INSERT INTO [core].[donor_summary] ([controln]) VALUES (@new_controln);

        IF @own_transaction = 1 COMMIT TRANSACTION;
    END TRY
    BEGIN CATCH
        IF @own_transaction = 1 AND @@TRANCOUNT > 0 ROLLBACK TRANSACTION;
        SET @new_controln = NULL;
        THROW;
    END CATCH;
END;
GO
PRINT 'Procedures core.validate_new_donor, core.check_new_donor, and core.add_donor are in place.';
GO

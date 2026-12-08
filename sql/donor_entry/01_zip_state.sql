-- Load the ZIP code to state reference (M2, docs/decisions.md D7). Run as sa by
-- scripts/create_donor_entry.sh, which copies data/reference/zip_state.csv into the
-- container and passes its row count as the sqlcmd variable EXPECTED_ZIP_ROWS.
-- Safe to run again: the table is created only if missing, and its rows are reloaded.
-- scripts/create_core.sh drops only the tables it creates, so it leaves this one in place.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
IF OBJECT_ID(N'core.zip_state', N'U') IS NULL
    CREATE TABLE [core].[zip_state] (
        [zip_code] char(5) NOT NULL,
        [state] char(2) NOT NULL,
        [is_active] bit NOT NULL,
        CONSTRAINT [pk_zip_state] PRIMARY KEY ([zip_code]),
        CONSTRAINT [ck_zip_state_zip_code] CHECK ([zip_code] LIKE '[0-9][0-9][0-9][0-9][0-9]'),
        CONSTRAINT [ck_zip_state_state] CHECK ([state] LIKE '[A-Z][A-Z]')
    );
GO
TRUNCATE TABLE [core].[zip_state];
-- CHECK_CONSTRAINTS applies the table's CHECK constraints to the loaded rows, which
-- BULK INSERT skips by default.
BULK INSERT [core].[zip_state]
FROM '/tmp/donor_entry/zip_state.csv'
WITH (FORMAT = 'CSV', FIRSTROW = 2, FIELDTERMINATOR = ',', ROWTERMINATOR = '0x0a',
      TABLOCK, CHECK_CONSTRAINTS);

DECLARE @rows int = (SELECT COUNT(*) FROM [core].[zip_state]);
DECLARE @message nvarchar(200);
IF @rows <> $(EXPECTED_ZIP_ROWS)
BEGIN
    SET @message = CONCAT(N'core.zip_state has ', @rows, N' rows; expected $(EXPECTED_ZIP_ROWS).');
    THROW 50015, @message, 1;
END;
DECLARE @active int = (SELECT COUNT(*) FROM [core].[zip_state] WHERE [is_active] = 1);
DECLARE @states int = (SELECT COUNT(DISTINCT [state]) FROM [core].[zip_state]);
PRINT CONCAT('core.zip_state: ', @rows, ' ZIP codes (expected $(EXPECTED_ZIP_ROWS)), ',
             @active, ' active, in ', @states, ' states.');
GO

-- Create the key sequence for donors added through the agent (M2, docs/decisions.md D7).
-- Run as sa by scripts/create_donor_entry.sh. Created only if missing, so a rebuild never
-- restarts it and an entered donor's key is never reused. NO CACHE means a restart of SQL
-- Server does not skip numbers; values used by a rolled-back insert are still skipped.
-- The start must match ENTERED_KEY_START in scripts/generate_core_sql.py.
USE [donor_intelligence];
GO
IF OBJECT_ID(N'core.entered_donor_key', N'SO') IS NULL
    CREATE SEQUENCE [core].[entered_donor_key] AS int
        START WITH 200001 INCREMENT BY 1 MINVALUE 200001 NO CYCLE NO CACHE;
GO
-- current_value is the start value until the first key is issued, then the last key issued.
DECLARE @current int = (SELECT CAST(current_value AS int) FROM sys.sequences
                        WHERE object_id = OBJECT_ID(N'core.entered_donor_key'));
PRINT CONCAT('core.entered_donor_key is in place; current value ', @current, '.');
GO

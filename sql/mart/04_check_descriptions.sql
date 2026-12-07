-- Check that every mart view and every mart view column has a description (M2).
-- Descriptions are MS_Description extended properties, stored by 03_descriptions.sql from
-- docs/mart_columns.csv. Lists every view or column without one, then stops with error
-- 50011 if there is any. Run by scripts/create_mart.sh after 03_descriptions.sql.
USE [donor_intelligence];
GO
SET NOCOUNT ON;

DECLARE @undescribed TABLE (object_name nvarchar(300) NOT NULL);

-- Views without a description.
INSERT INTO @undescribed (object_name)
SELECT CONCAT(N'mart.', v.name)
FROM sys.views AS v
WHERE v.schema_id = SCHEMA_ID(N'mart')
  AND NOT EXISTS (
      SELECT 1 FROM sys.extended_properties AS ep
      WHERE ep.class = 1 AND ep.major_id = v.object_id AND ep.minor_id = 0
        AND ep.name = N'MS_Description'
        AND LEN(CAST(ep.value AS nvarchar(4000))) > 0);

-- View columns without a description.
INSERT INTO @undescribed (object_name)
SELECT CONCAT(N'mart.', v.name, N'.', c.name)
FROM sys.views AS v
JOIN sys.columns AS c ON c.object_id = v.object_id
WHERE v.schema_id = SCHEMA_ID(N'mart')
  AND NOT EXISTS (
      SELECT 1 FROM sys.extended_properties AS ep
      WHERE ep.class = 1 AND ep.major_id = v.object_id AND ep.minor_id = c.column_id
        AND ep.name = N'MS_Description'
        AND LEN(CAST(ep.value AS nvarchar(4000))) > 0);

-- Report the coverage of each view.
DECLARE @report nvarchar(max) = (
    SELECT STRING_AGG(CAST(CONCAT(N'mart.', t.name, N': ', t.column_count, N' columns') AS nvarchar(max)), CHAR(10))
           WITHIN GROUP (ORDER BY t.name)
    FROM (
        SELECT v.name, COUNT(*) AS column_count
        FROM sys.views AS v
        JOIN sys.columns AS c ON c.object_id = v.object_id
        WHERE v.schema_id = SCHEMA_ID(N'mart')
        GROUP BY v.name
    ) AS t
);
PRINT @report;

DECLARE @count int = (SELECT COUNT(*) FROM @undescribed);
IF @count > 0
BEGIN
    DECLARE @list nvarchar(max) = (SELECT STRING_AGG(CAST(object_name AS nvarchar(max)), N', ') FROM @undescribed);
    DECLARE @message nvarchar(2048) = LEFT(CONCAT(@count, N' without a description: ', @list), 2048);
    THROW 50011, @message, 1;
END;
PRINT 'Every mart view and column has a description.';
GO

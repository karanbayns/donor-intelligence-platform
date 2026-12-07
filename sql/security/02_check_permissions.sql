-- Check the configuration of the agent_reader login and user (M1-11). Run as sa.
-- Reads the permission catalogs, so it also covers permissions that would be unsafe to test
-- by trying them, such as running core.load_all. Each check counts the rows returned by a
-- query that lists problems, so zero rows means the check passes. Every check runs; the
-- results are then printed, and the file stops with error 50010 if at least one failed.
USE [donor_intelligence];
GO
SET NOCOUNT ON;
DECLARE @results TABLE (id char(3), rule_text varchar(200), failing_rows bigint);
DECLARE @n bigint;

-- P01. The login and user exist, the login is enabled, and the user is mapped to the login
-- (the two share a security identifier, sid).
SELECT @n = COUNT_BIG(*) FROM (
    SELECT 'login missing' AS problem WHERE SUSER_ID(N'agent_reader') IS NULL
    UNION ALL
    SELECT 'user missing' WHERE DATABASE_PRINCIPAL_ID(N'agent_reader') IS NULL
    UNION ALL
    SELECT 'login disabled' FROM sys.server_principals
    WHERE name = N'agent_reader' AND is_disabled = 1
    UNION ALL
    SELECT 'user not mapped to the login' FROM sys.database_principals AS d
    WHERE d.name = N'agent_reader'
      AND NOT EXISTS (SELECT 1 FROM sys.server_principals AS s
                      WHERE s.name = N'agent_reader' AND s.sid = d.sid)
) AS failing;
INSERT @results VALUES ('P01', 'Login and user exist, login enabled, user mapped to login', @n);

-- P02. The user's database permissions are exactly the expected set: CONNECT, SELECT on
-- mart, and seven DENY permissions on each of stg and core. A missing permission and an
-- extra one both appear as failing rows.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT COALESCE(e.state_desc, a.state_desc) AS state_desc,
           COALESCE(e.permission_name, a.permission_name) AS permission_name,
           COALESCE(e.securable, a.securable) AS securable,
           IIF(a.permission_name IS NULL, 'missing', 'not expected') AS problem
    FROM (
        SELECT 'GRANT', 'CONNECT', 'database'
        UNION ALL SELECT 'GRANT', 'SELECT', 'schema mart'
        UNION ALL
        SELECT 'DENY', p.permission_name, CONCAT('schema ', s.schema_name)
        FROM (VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'), ('EXECUTE'), ('ALTER'),
                     ('VIEW DEFINITION')) AS p (permission_name)
        CROSS JOIN (VALUES ('stg'), ('core')) AS s (schema_name)
    ) AS e (state_desc, permission_name, securable)
    FULL OUTER JOIN (
        SELECT dp.state_desc COLLATE DATABASE_DEFAULT,
               dp.permission_name COLLATE DATABASE_DEFAULT,
               CASE dp.class
                   WHEN 0 THEN 'database'
                   WHEN 3 THEN CONCAT('schema ', SCHEMA_NAME(dp.major_id))
                   ELSE CONCAT(dp.class_desc, ' ', OBJECT_SCHEMA_NAME(dp.major_id), '.',
                               OBJECT_NAME(dp.major_id))
               END COLLATE DATABASE_DEFAULT
        FROM sys.database_permissions AS dp
        WHERE dp.grantee_principal_id = DATABASE_PRINCIPAL_ID(N'agent_reader')
    ) AS a (state_desc, permission_name, securable)
        ON a.state_desc = e.state_desc
       AND a.permission_name = e.permission_name
       AND a.securable = e.securable
    WHERE e.permission_name IS NULL OR a.permission_name IS NULL
) AS failing;
INSERT @results VALUES ('P02', 'Database permissions are exactly the expected set', @n);

-- P03. The user belongs to no database role, so no role adds permissions. Membership of the
-- public role is implicit and is not listed in the catalog.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT USER_NAME(rm.role_principal_id) AS role_name
    FROM sys.database_role_members AS rm
    WHERE rm.member_principal_id = DATABASE_PRINCIPAL_ID(N'agent_reader')
) AS failing;
INSERT @results VALUES ('P03', 'User belongs to no database role', @n);

-- P04. At server level, the login belongs to no server role and has no permission other
-- than CONNECT SQL, which allows it to connect.
SELECT @n = COUNT_BIG(*) FROM (
    SELECT SUSER_NAME(srm.role_principal_id) AS problem
    FROM sys.server_role_members AS srm
    WHERE srm.member_principal_id = SUSER_ID(N'agent_reader')
    UNION ALL
    SELECT CONCAT(sp.state_desc, ' ', sp.permission_name)
    FROM sys.server_permissions AS sp
    WHERE sp.grantee_principal_id = SUSER_ID(N'agent_reader')
      AND NOT (sp.state_desc = 'GRANT' AND sp.permission_name = 'CONNECT SQL')
) AS failing;
INSERT @results VALUES ('P04', 'Login has no server role and only CONNECT SQL', @n);

-- Report every result, then stop with an error if any check failed.
DECLARE @report varchar(8000), @message nvarchar(200);
SELECT @report = STRING_AGG(CONCAT(IIF(failing_rows = 0, 'PASS ', 'FAIL '), id, ' ', rule_text,
                                   IIF(failing_rows = 0, '', CONCAT(' (', failing_rows, ' failing rows)'))),
                            CHAR(10)) WITHIN GROUP (ORDER BY id)
FROM @results;
PRINT @report;
SELECT @n = COUNT_BIG(*) FROM @results WHERE failing_rows <> 0;
IF @n > 0
BEGIN
    SET @message = CONCAT(@n, ' check(s) failed in 02_check_permissions.sql.');
    THROW 50010, @message, 1;
END;
PRINT 'All checks in 02_check_permissions.sql passed.';
GO

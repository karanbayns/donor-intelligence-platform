-- Create the agent_writer login, which may only add donors (M2, docs/decisions.md D7).
-- Run as sa by scripts/create_donor_entry.sh, which passes the password from .env as the
-- sqlcmd scripting variable AGENT_WRITER_PASSWORD. Safe to run more than once, as with
-- agent_reader (sql/security/01_create_agent_reader.sql).
-- agent_writer may execute core.check_new_donor and core.add_donor, and nothing else. It is
-- denied direct access to the tables: the procedures reach them through ownership chaining.
-- EXECUTE is not denied on the core schema, because a DENY on the schema would override the
-- two GRANTs on its procedures.

-- 1. The login: server level, stored in master.
USE [master];
GO
IF SUSER_ID(N'agent_writer') IS NULL
    CREATE LOGIN [agent_writer]
    WITH PASSWORD = N'$(AGENT_WRITER_PASSWORD)',
         DEFAULT_DATABASE = [donor_intelligence],
         CHECK_POLICY = ON,
         CHECK_EXPIRATION = OFF;
ELSE IF EXISTS (SELECT 1 FROM sys.sql_logins
                WHERE name = N'agent_writer'
                  AND PWDCOMPARE(N'$(AGENT_WRITER_PASSWORD)', password_hash) = 0)
    ALTER LOGIN [agent_writer] WITH PASSWORD = N'$(AGENT_WRITER_PASSWORD)';
GO

-- 2. The user: database level, mapped to the login.
USE [donor_intelligence];
GO
IF DATABASE_PRINCIPAL_ID(N'agent_writer') IS NULL
    CREATE USER [agent_writer] FOR LOGIN [agent_writer];
ELSE
    ALTER USER [agent_writer] WITH LOGIN = [agent_writer];
GO

-- 3. Permission to run the two procedures, and nothing else.
GRANT EXECUTE ON OBJECT::[core].[check_new_donor] TO [agent_writer];
GRANT EXECUTE ON OBJECT::[core].[add_donor] TO [agent_writer];

-- 4. Explicit DENY on every schema, so that a role membership added later cannot open them.
DENY SELECT, INSERT, UPDATE, DELETE, ALTER, VIEW DEFINITION ON SCHEMA::[core] TO [agent_writer];
DENY SELECT, INSERT, UPDATE, DELETE, EXECUTE, ALTER, VIEW DEFINITION ON SCHEMA::[stg] TO [agent_writer];
DENY SELECT, INSERT, UPDATE, DELETE, EXECUTE, ALTER, VIEW DEFINITION ON SCHEMA::[mart] TO [agent_writer];
GO
PRINT 'Login and user agent_writer are in place.';
GO

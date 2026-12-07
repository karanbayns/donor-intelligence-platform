-- Create the read-only login that the agent will use in M3 (M1-11).
-- Run as sa by scripts/create_agent_login.sh, which passes the password from .env as the
-- sqlcmd scripting variable AGENT_DB_PASSWORD. Safe to run more than once: the login and
-- user are created only if they do not exist, an existing login gets the password from
-- .env only if it has changed, and GRANT and DENY can be repeated.
-- Design (docs/decisions.md): the agent reads only the mart views. Ownership chaining lets
-- those views read core, because views and tables have the same owner (dbo), so the DENY
-- on core does not block reads through mart.

-- 1. The login: server level, stored in master. It allows a connection to SQL Server.
USE [master];
GO
IF SUSER_ID(N'agent_reader') IS NULL
    CREATE LOGIN [agent_reader]
    WITH PASSWORD = N'$(AGENT_DB_PASSWORD)',
         DEFAULT_DATABASE = [donor_intelligence],
         CHECK_POLICY = ON,
         CHECK_EXPIRATION = OFF;
-- PWDCOMPARE returns 1 when the password matches the stored hash, so the password is
-- changed only when .env holds a new one.
ELSE IF EXISTS (SELECT 1 FROM sys.sql_logins
                WHERE name = N'agent_reader'
                  AND PWDCOMPARE(N'$(AGENT_DB_PASSWORD)', password_hash) = 0)
    ALTER LOGIN [agent_reader] WITH PASSWORD = N'$(AGENT_DB_PASSWORD)';
GO

-- 2. The user: database level, mapped to the login. Permissions are granted to the user.
-- If the user already exists, ALTER USER reconnects it to the login, which repairs the
-- mapping if the login was dropped and created again.
USE [donor_intelligence];
GO
IF DATABASE_PRINCIPAL_ID(N'agent_reader') IS NULL
    CREATE USER [agent_reader] FOR LOGIN [agent_reader];
ELSE
    ALTER USER [agent_reader] WITH LOGIN = [agent_reader];
GO

-- 3. Read access to every view in mart, including views added later.
GRANT SELECT ON SCHEMA::[mart] TO [agent_reader];

-- 4. Explicit DENY on stg and core. Not granting is already enough to block access; DENY
-- also overrides any permission granted later, for example through a role.
DENY SELECT, INSERT, UPDATE, DELETE, EXECUTE, ALTER, VIEW DEFINITION ON SCHEMA::[stg] TO [agent_reader];
DENY SELECT, INSERT, UPDATE, DELETE, EXECUTE, ALTER, VIEW DEFINITION ON SCHEMA::[core] TO [agent_reader];
GO
PRINT 'Login and user agent_reader are in place.';
GO

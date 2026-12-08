"""Database connection for the AI agent (M2).

The agent connects to SQL Server as agent_reader, the read-only login created in M1-11
(docs/decisions.md, D5), which can read only the mart views. The driver is pymssql
(docs/decisions.md, D6). The password is read from the environment variable
AGENT_DB_PASSWORD, so run commands with uv's --env-file option, from the repository root:

    uv run --env-file .env python -m agent.check_connection
"""

import os

import pymssql

# 127.0.0.1 rather than localhost, so that the connection goes to the local address
# directly, as the container publishes SQL Server on port 1433 of this machine.
SERVER = "127.0.0.1"
PORT = 1433
DATABASE = "donor_intelligence"
LOGIN = "agent_reader"

# Seconds to wait for the login to succeed before giving up.
LOGIN_TIMEOUT_SECONDS = 5
# Seconds that any single query may run before the driver cancels it.
QUERY_TIMEOUT_SECONDS = 30


def connect(query_timeout_seconds: int = QUERY_TIMEOUT_SECONDS) -> pymssql.Connection:
    """Open a connection to donor_intelligence as agent_reader.

    query_timeout_seconds is the limit for each query; the default suits the agent, and
    agent/check_query_tool.py passes a shorter one to test the timeout quickly.
    """
    password = os.environ.get("AGENT_DB_PASSWORD")
    if not password:
        raise RuntimeError(
            "AGENT_DB_PASSWORD is not set. Run the command from the repository root "
            "with: uv run --env-file .env ..."
        )

    # encryption="require" makes the connection fail rather than fall back to an
    # unencrypted one. The container's certificate is self-signed and is not validated,
    # as with sqlcmd -C in the shell scripts. That is acceptable only for this local
    # development container: against a real server, the certificate must be validated.
    return pymssql.connect(
        server=SERVER,
        port=PORT,
        user=LOGIN,
        password=password,
        database=DATABASE,
        timeout=query_timeout_seconds,
        login_timeout=LOGIN_TIMEOUT_SECONDS,
        encryption="require",
    )

"""The agent's query tool: run one read-only SELECT statement against the mart (M2).

The model writes the SQL, so every statement passes three layers of protection:

1. validate_sql() parses the SQL with sqlglot and accepts only one SELECT statement
   (a WITH clause and UNION are allowed) with no INTO, reading only mart views and
   names defined in its own WITH clause. Rejections go back to the model to correct.
2. The statement runs as agent_reader, which can only read the mart views (M1-11, D5).
   This is the real guarantee: it holds even if the validator misses something.
3. The 30-second query timeout from agent/db.py, and a row limit. At most max_rows + 1
   rows are fetched; if the extra row exists, the result is marked as truncated. The
   SQL itself is never rewritten, so what runs is exactly what the model wrote.
"""

import datetime
import time
from dataclasses import dataclass
from decimal import Decimal

import pymssql
import sqlglot
from sqlglot import exp

from agent.db import connect

DEFAULT_MAX_ROWS = 100
MAX_SQL_LENGTH = 10_000

# Statement types that are never allowed anywhere in the parsed SQL.
FORBIDDEN_NODES = tuple(
    getattr(exp, name)
    for name in ("Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter",
                 "TruncateTable", "Grant", "Command", "Execute")
    if hasattr(exp, name)
)

# The tool's definition for the Claude API.
QUERY_TOOL = {
    "name": "run_sql_query",
    "description": (
        "Run one read-only T-SQL SELECT statement against the donor database and return "
        "the rows. Only views in the mart schema can be read. At most "
        f"{DEFAULT_MAX_ROWS} rows are returned; if a result is truncated, aggregate or "
        "filter instead of drawing conclusions from the partial rows."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {
                "type": "string",
                "description": "One T-SQL SELECT statement that reads only mart views.",
            }
        },
        "required": ["sql"],
    },
}


class QueryRejected(Exception):
    """The SQL failed validation and was not sent to the database."""


class QueryFailed(Exception):
    """The database returned an error, or the query timed out."""


@dataclass
class QueryResult:
    sql: str
    columns: list[str]
    rows: list[list]
    truncated: bool
    max_rows: int
    elapsed_seconds: float

    def to_model_dict(self) -> dict:
        """Return the result in the form sent back to the model."""
        return {
            "columns": self.columns,
            "rows": self.rows,
            "row_count": len(self.rows),
            "truncated": self.truncated,
            "note": (f"Only the first {self.max_rows} rows are shown." if self.truncated else ""),
        }


def validate_sql(sql: str) -> list[str]:
    """Return the problems that stop sql from running; an empty list means it is valid."""
    if not sql.strip():
        return ["The SQL is empty."]
    if len(sql) > MAX_SQL_LENGTH:
        return [f"The SQL is longer than {MAX_SQL_LENGTH} characters."]
    try:
        statements = [s for s in sqlglot.parse(sql, read="tsql") if s is not None]
    except sqlglot.errors.ParseError as error:
        return [f"The SQL could not be parsed as T-SQL: {str(error).splitlines()[0]}"]
    if len(statements) != 1:
        return [f"Send exactly one statement; found {len(statements)}."]

    root = statements[0]
    problems = []
    if not isinstance(root, (exp.Select, exp.SetOperation)):
        problems.append("Only a SELECT statement is allowed.")
    for node in root.find_all(*FORBIDDEN_NODES):
        problems.append(f"{type(node).__name__} is not allowed.")
    if any(select.args.get("into") for select in root.find_all(exp.Select)):
        problems.append("SELECT ... INTO is not allowed.")

    cte_names = {cte.alias_or_name.lower() for cte in root.find_all(exp.CTE)}
    for table in root.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            problems.append("Only mart views can be read; table functions are not allowed.")
        elif table.catalog:
            problems.append(f"Do not name a database ({table.catalog}); read only mart views.")
        elif table.db.lower() == "mart":
            continue
        elif not table.db and table.name.lower() in cte_names:
            continue
        elif not table.db:
            problems.append(
                f"{table.name} has no schema; name mart views with their schema, "
                f"for example mart.{table.name}."
            )
        else:
            problems.append(
                f"{table.db}.{table.name} is not a mart view; read only views in the mart schema."
            )
    # Report each problem once, in the order found.
    return list(dict.fromkeys(problems))


def to_model_value(value):
    """Convert a database value to text or a number the model reads reliably."""
    if isinstance(value, Decimal):
        return format(value, "f")  # exact, never rounded or in scientific notation
    if isinstance(value, datetime.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    return value


def run_query(sql: str, max_rows: int = DEFAULT_MAX_ROWS) -> QueryResult:
    """Validate sql, run it as agent_reader, and return at most max_rows rows."""
    problems = validate_sql(sql)
    if problems:
        raise QueryRejected(" ".join(problems))

    start = time.perf_counter()
    connection = connect()
    try:
        cursor = connection.cursor()
        cursor.execute(sql)
        columns = [
            description[0] or f"column_{position}"
            for position, description in enumerate(cursor.description or [], start=1)
        ]
        fetched = cursor.fetchmany(max_rows + 1) if columns else []
    except pymssql.Error as error:
        raise QueryFailed(str(error)) from None
    finally:
        connection.close()

    truncated = len(fetched) > max_rows
    rows = [[to_model_value(value) for value in row] for row in fetched[:max_rows]]
    return QueryResult(
        sql=sql,
        columns=columns,
        rows=rows,
        truncated=truncated,
        max_rows=max_rows,
        elapsed_seconds=round(time.perf_counter() - start, 3),
    )

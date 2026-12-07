"""Describe the mart views to the language model (M2).

Reads every view and column in the mart schema, with its data type and its description,
from the SQL Server catalog. The descriptions are MS_Description extended properties,
stored from docs/mart_columns.csv by sql/mart/03_descriptions.sql. Reading them through
the agent's own connection means the model is told about exactly the views that the
agent_reader login can query.
"""

from dataclasses import dataclass, field

SCHEMA_QUERY = """
SELECT v.name AS view_name,
       CAST(vp.value AS nvarchar(4000)) AS view_description,
       c.name AS column_name,
       t.name AS type_name,
       c.max_length,
       c.precision,
       c.scale,
       c.is_nullable,
       CAST(cp.value AS nvarchar(4000)) AS column_description
FROM sys.views AS v
JOIN sys.columns AS c ON c.object_id = v.object_id
JOIN sys.types AS t ON t.user_type_id = c.user_type_id
LEFT JOIN sys.extended_properties AS vp
       ON vp.class = 1 AND vp.major_id = v.object_id AND vp.minor_id = 0
      AND vp.name = N'MS_Description'
LEFT JOIN sys.extended_properties AS cp
       ON cp.class = 1 AND cp.major_id = v.object_id AND cp.minor_id = c.column_id
      AND cp.name = N'MS_Description'
WHERE v.schema_id = SCHEMA_ID(N'mart')
ORDER BY v.name, c.column_id;
"""


@dataclass
class MartColumn:
    name: str
    sql_type: str
    nullable: bool
    description: str | None


@dataclass
class MartView:
    name: str
    description: str | None
    columns: list[MartColumn] = field(default_factory=list)


def format_type(type_name: str, max_length: int, precision: int, scale: int) -> str:
    """Return a column's type as it would be written in T-SQL, such as decimal(7,2)."""
    if type_name in ("varchar", "char", "varbinary", "binary"):
        return f"{type_name}({'max' if max_length == -1 else max_length})"
    if type_name in ("nvarchar", "nchar"):
        # sys.columns gives the length in bytes; each of these characters takes two.
        return f"{type_name}({'max' if max_length == -1 else max_length // 2})"
    if type_name in ("decimal", "numeric"):
        return f"{type_name}({precision},{scale})"
    return type_name


def load_mart_schema(connection) -> list[MartView]:
    """Read the mart views, their columns, and their descriptions from the catalog."""
    cursor = connection.cursor()
    cursor.execute(SCHEMA_QUERY)
    views: dict[str, MartView] = {}
    for (view_name, view_description, column_name, type_name,
         max_length, precision, scale, is_nullable, column_description) in cursor.fetchall():
        view = views.setdefault(view_name, MartView(view_name, view_description))
        view.columns.append(MartColumn(
            name=column_name,
            sql_type=format_type(type_name, max_length, precision, scale),
            nullable=bool(is_nullable),
            description=column_description,
        ))
    return list(views.values())


def format_for_prompt(views: list[MartView]) -> str:
    """Format the mart schema as compact text for the model's instructions."""
    lines = ["The database is SQL Server. Query only these views in the mart schema."]
    for view in views:
        lines.append("")
        lines.append(f"mart.{view.name}: {view.description or '(no description)'}")
        for column in view.columns:
            null_text = "NULL allowed" if column.nullable else "not NULL"
            lines.append(
                f"- {column.name} ({column.sql_type}, {null_text}): "
                f"{column.description or '(no description)'}"
            )
    return "\n".join(lines)

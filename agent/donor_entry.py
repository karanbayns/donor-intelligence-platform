"""The agent's donor entry tool: preview a new donor, and add it once the user confirms (M2).

Claude can call only the preview, through the propose_new_donor tool. preview_donor()
runs core.check_new_donor as agent_writer, which validates the donor, lists possible
duplicates, and changes nothing. add_donor() runs core.add_donor, and is called only by
the application after the user confirms (agent/assistant.py, Assistant.decide), never by
the model. It passes exactly the inputs that were previewed, and the procedure validates
them again and checks for duplicates again inside its own transaction.

Every donor added this way is fictional. Names are not stored.
"""

from dataclasses import dataclass, field

import pymssql

from agent.db import connect_writer

# Error numbers raised by core.add_donor (sql/donor_entry/03_procedures.sql).
INVALID_DONOR_ERROR = 50020
UNCONFIRMED_DUPLICATE_ERROR = 50021

# The procedures' parameters, in order, with the Python type each value must have.
TEXT_FIELDS = ("state", "gender", "zip", "homeownr")
INTEGER_FIELDS = ("birth_year", "birth_month", "age", "income")
FIELDS = ("state", "gender", "zip", "birth_year", "birth_month", "age", "homeownr", "income")

# The tool's definition for the Claude API.
PROPOSE_DONOR_TOOL = {
    "name": "propose_new_donor",
    "description": (
        "Check one new donor before it is added, and show the result to the user. This tool "
        "never adds the donor: it validates the values, returns the values that would be "
        "stored and any possible duplicates, and the application then asks the user to "
        "confirm or cancel. Use it only when the user asks to add a donor, and only with "
        "values the user gave. State and gender are required; every other field is optional."
    ),
    "input_schema": {
        "type": "object",
        "properties": {
            "state": {"type": "string",
                      "description": "Two-letter state abbreviation, for example OR."},
            "gender": {"type": "string",
                       "description": "M = male, F = female, U = unknown, J = joint account."},
            "zip": {"type": "string",
                    "description": "Five-digit ZIP code, as text so that leading zeros are kept."},
            "birth_year": {"type": "integer",
                           "description": "Year of birth. Give it together with birth_month."},
            "birth_month": {"type": "integer",
                            "description": "Month of birth, 1 to 12. Give it together with birth_year."},
            "age": {"type": "integer",
                    "description": "Age in years, 1 to 120. Must agree with the birth date if both are given."},
            "homeownr": {"type": "string", "description": "H = home owner, U = unknown."},
            "income": {"type": "integer", "description": "Household income category, 1 to 7."},
        },
        "required": ["state", "gender"],
        "additionalProperties": False,
    },
}


class DonorNotAdded(Exception):
    """The donor was not previewed or not added. number is the SQL Server error number, if any."""

    def __init__(self, message: str, number: int | None = None) -> None:
        super().__init__(message)
        self.number = number


@dataclass
class DonorProposal:
    inputs: dict  # the values passed to the procedures, one per name in FIELDS
    is_valid: bool
    problems: str = ""
    values: dict = field(default_factory=dict)  # the values that would be stored
    duplicate_count: int = 0
    duplicate_keys: list[int] = field(default_factory=list)  # at most 20

    def to_model_dict(self) -> dict:
        """Return the result in the form sent back to the model."""
        if not self.is_valid:
            return {
                "status": "refused",
                "problems": self.problems,
                "note": "Nothing was added. Explain the problems and ask the user for corrected values.",
            }
        return {
            "status": "awaiting the user's confirmation",
            "values_to_store": self.values,
            "possible_duplicate_count": self.duplicate_count,
            "possible_duplicate_keys": self.duplicate_keys,
            "note": ("Nothing has been added. The application now shows this proposal to the "
                     "user, who confirms or cancels it; you cannot add the donor yourself."),
        }

    def to_log_dict(self) -> dict:
        """Return the fields written to the audit log."""
        return {
            "is_valid": self.is_valid,
            "problems": self.problems or None,
            "inputs": self.inputs,
            "values": self.values or None,
            "duplicate_count": self.duplicate_count,
            "duplicate_keys": self.duplicate_keys,
        }


def check_inputs(arguments) -> tuple[dict, list[str]]:
    """Return the procedure inputs and the problems found before the database is called.

    The database checks every rule about the values. This function checks only what the
    database cannot: that no unknown field was sent (names, for example, are not stored),
    and that each value has the right type.
    """
    if not isinstance(arguments, dict):
        return {}, ["The tool input must be an object."]
    problems = [f"{name} is not a field that can be stored." for name in arguments
                if name not in FIELDS]
    inputs = {}
    for name in FIELDS:
        value = arguments.get(name)
        if value is None or (isinstance(value, str) and not value.strip()):
            inputs[name] = None
        elif name in TEXT_FIELDS:
            inputs[name] = str(value).strip()
        elif isinstance(value, bool):
            problems.append(f"{name} must be a whole number.")
        elif isinstance(value, int):
            inputs[name] = value
        elif isinstance(value, str) and value.strip().isdigit():
            inputs[name] = int(value.strip())
        else:
            problems.append(f"{name} must be a whole number.")
    return inputs, problems


def preview_donor(arguments) -> DonorProposal:
    """Validate a donor with core.check_new_donor; nothing is written."""
    inputs, problems = check_inputs(arguments)
    if problems:
        return DonorProposal(inputs=inputs, is_valid=False, problems=" ".join(problems))

    connection = connect_writer()
    try:
        cursor = connection.cursor(as_dict=True)
        cursor.execute(
            "EXEC core.check_new_donor @state = %s, @gender = %s, @zip = %s, "
            "@birth_year = %s, @birth_month = %s, @age = %s, @homeownr = %s, @income = %s;",
            tuple(inputs[name] for name in FIELDS),
        )
        row = cursor.fetchone()
    except pymssql.Error as error:
        raise DonorNotAdded(server_message(error), error_number(error)) from None
    finally:
        connection.close()
    if row is None:
        raise DonorNotAdded("core.check_new_donor returned no result.")

    if not row["is_valid"]:
        return DonorProposal(inputs=inputs, is_valid=False, problems=row["problems"] or "")
    birth_date = row["birth_date"]
    values = {
        "state": row["state"],
        "gender": row["gender"],
        "zip": row["zip"],
        "birth_date": birth_date.isoformat() if birth_date else None,
        "age": row["age"],
        "ageflag": row["ageflag"],
        "homeownr": row["homeownr"],
        "income": row["income"],
    }
    keys = row["possible_duplicates"]
    return DonorProposal(
        inputs=inputs,
        is_valid=True,
        values=values,
        duplicate_count=row["possible_duplicate_count"] or 0,
        duplicate_keys=[int(key) for key in keys.split(", ")] if keys else [],
    )


def add_donor(proposal: DonorProposal, confirm_duplicates: bool) -> int:
    """Add a previewed donor with core.add_donor, and return its new key.

    Call this only after the user has confirmed the proposal. Raises DonorNotAdded if the
    donor is not added, for example when a possible duplicate is not confirmed.
    """
    if not proposal.is_valid:
        raise DonorNotAdded("An invalid proposal cannot be added.", INVALID_DONOR_ERROR)

    connection = connect_writer()
    try:
        cursor = connection.cursor()
        cursor.execute(
            "SET NOCOUNT ON; DECLARE @new_controln int; "
            "EXEC core.add_donor @state = %s, @gender = %s, @zip = %s, "
            "@birth_year = %s, @birth_month = %s, @age = %s, @homeownr = %s, @income = %s, "
            "@confirm_duplicates = %s, @new_controln = @new_controln OUTPUT; "
            "SELECT @new_controln AS new_controln;",
            tuple(proposal.inputs[name] for name in FIELDS) + (1 if confirm_duplicates else 0,),
        )
        row = cursor.fetchone()
    except pymssql.Error as error:
        raise DonorNotAdded(server_message(error), error_number(error)) from None
    finally:
        connection.close()
    if row is None or row[0] is None:
        raise DonorNotAdded("core.add_donor did not return a new key.")
    return int(row[0])


def error_number(error: Exception) -> int | None:
    """Return the SQL Server error number from a pymssql error, if it carries one."""
    if error.args and isinstance(error.args[0], int):
        return error.args[0]
    return None


def server_message(error: Exception) -> str:
    """Return the SQL Server message from a pymssql error, without the driver's own text."""
    if len(error.args) > 1:
        text = error.args[1]
        if isinstance(text, bytes):
            text = text.decode("utf-8", errors="replace")
        text = str(text).split("DB-Lib error message")[0].strip()
        if text:
            return text
    return str(error)

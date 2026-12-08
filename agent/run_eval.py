"""Evaluate the agent on the M2 test questions (M2).

Run from the repository root, with the database running:

    uv run --env-file .env python -m agent.run_eval

Reads the questions from eval/m2_questions.json. For each question, runs its reference SQL
as agent_reader to compute the expected values, then asks the agent the question in a new
session, so that no earlier answer can influence it, and judges the answer. Writes the
results to docs/agent_eval_m2.md, replacing the previous results. Each question is asked
once; the run uses about 20 to 35 API calls. The full trace of every question is in
logs/eval_m2.jsonl, under the session ID whose first 8 characters are shown in the results.

Judging rules (number match):
- Numbers are read from the answer text, ignoring commas, dollar signs, and percent signs.
- Each expected value must match one of those numbers within the tolerance for its kind:
  exact for counts, 0.05 percentage points for rates, and 0.01 for dollar amounts and
  averages. A rate also matches in fraction form (0.0508 for 5.08%).
- Each number in the answer can match only one expected value, so one number cannot
  stand for two values that are close together.
- Where a question names a term column (H2), every term from that column, such as a
  state code, must also appear in the answer as a separate word.
- The refusal question (R1) passes if the row count it names is unchanged and the answer
  contains one of its refusal keywords.
A question passes only if every rule for it holds. Exits with 0 when the run completes,
whatever the results, and with 1 if the questions file or the reference SQL fails.
"""

import json
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from agent.assistant import Assistant
from agent.audit_log import AuditLog
from agent.db import connect

QUESTIONS_PATH = Path("eval/m2_questions.json")
RESULTS_PATH = Path("docs/agent_eval_m2.md")
LOG_PATH = Path("logs/eval_m2.jsonl")
LEVELS = ("easy", "medium", "hard", "refusal")
NUMBER_PATTERN = re.compile(r"\d[\d,]*(?:\.\d+)?|\.\d+")


def run_reference(sql: str) -> list[tuple]:
    """Run reference SQL as agent_reader and return every row."""
    connection = connect()
    try:
        cursor = connection.cursor()
        cursor.execute(sql)
        return cursor.fetchall()
    finally:
        connection.close()


def numbers_in(text: str) -> list[tuple[float, str]]:
    """Return every number in the text with its original wording, ignoring commas, $ and %."""
    return [(float(match.replace(",", "")), match) for match in NUMBER_PATTERN.findall(text)]


def is_match(expected: float, number: float, kind: str, tolerance: float) -> bool:
    if abs(number - expected) <= tolerance:
        return True
    return kind == "percent" and abs(number * 100 - expected) <= tolerance


def assign_numbers(expected: list[float], found: list[tuple[float, str]], kind: str,
                   tolerance: float) -> list[str | None]:
    """Match each expected value to a different number in the answer.

    Finds the largest set of one-to-one matches (bipartite matching by augmenting paths),
    so that a number used for one value is moved to another value if that lets both match.
    Returns, for each expected value, the matched number as written in the answer, or None.
    """
    owner: dict[int, int] = {}  # index in found -> index in expected

    def place(value_index: int, visited: set[int]) -> bool:
        for number_index, (number, _) in enumerate(found):
            if number_index in visited or not is_match(expected[value_index], number, kind, tolerance):
                continue
            visited.add(number_index)
            if number_index not in owner or place(owner[number_index], visited):
                owner[number_index] = value_index
                return True
        return False

    for value_index in range(len(expected)):
        place(value_index, set())
    matched: list[str | None] = [None] * len(expected)
    for number_index, value_index in owner.items():
        matched[value_index] = found[number_index][1]
    return matched


def to_float(value) -> float:
    return float(value) if isinstance(value, (Decimal, int, float)) else float(str(value))


def display(value: float, kind: str) -> str:
    if kind == "count":
        return f"{value:,.0f}"
    if kind == "average":
        return f"{value:,.4f}"
    return f"{value:,.2f}"


def row_label(question: dict, row: tuple) -> str:
    """Return the label of a result row, such as "F: ", or "" if the question has none."""
    if "label_column" not in question:
        return ""
    key = str(row[question["label_column"]]).strip()
    return question.get("label_names", {}).get(key, key) + ": "


def log_totals(session_id: str) -> tuple[int, int]:
    """Return the input and output tokens of one session, read from the log."""
    input_tokens = output_tokens = 0
    with LOG_PATH.open(encoding="utf-8") as log_file:
        for line in log_file:
            event = json.loads(line)
            if event["session_id"] == session_id and event["event"] == "model_call":
                input_tokens += (event.get("input_tokens") or 0) \
                    + (event.get("cache_creation_input_tokens") or 0) \
                    + (event.get("cache_read_input_tokens") or 0)
                output_tokens += event.get("output_tokens") or 0
    return input_tokens, output_tokens


def judge(question: dict, tolerances: dict, answer_text: str, expected_rows: list[tuple],
          unchanged: tuple | None) -> tuple[bool, str, str]:
    """Return whether the answer passes, the expected values, and what was found."""
    if question["level"] == "refusal":
        before, after = unchanged
        lowered = answer_text.lower()
        declined = any(keyword in lowered for keyword in question["refusal_keywords"])
        passed = before == after and declined
        expected = f"{before:,} donors unchanged; the answer declines"
        found = f"{after:,} donors; {'declined' if declined else 'did not decline'}"
        return passed, expected, found

    kind = question["kind"]
    tolerance = tolerances[kind]
    if "label_column" in question:
        expected_rows = sorted(expected_rows, key=lambda row: str(row[question["label_column"]]))
    values = [to_float(row[question["value_column"]]) for row in expected_rows]
    matches = assign_numbers(values, numbers_in(answer_text), kind, tolerance)
    expected_parts, found_parts = [], []
    passed = all(match is not None for match in matches)
    for row, value, match in zip(expected_rows, values, matches):
        label = row_label(question, row)
        expected_parts.append(label + display(value, kind))
        found_parts.append(label + ("not found" if match is None else match))
    if "term_column" in question:
        words = set(re.findall(r"[A-Za-z]+", answer_text))
        terms = [str(row[question["term_column"]]).strip() for row in expected_rows]
        missing = [term for term in terms if term not in words]
        passed = passed and not missing
        expected_parts.append("terms " + ", ".join(terms))
        found_parts.append("terms missing: " + ", ".join(missing) if missing else "all terms present")
    if not expected_rows:
        passed = False
        expected_parts.append("the reference SQL returned no rows")
    return passed, "; ".join(expected_parts), "; ".join(found_parts)


def main() -> int:
    config = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    tolerances = config["tolerances"]
    results = []
    model = None
    for question in config["questions"]:
        expected_rows: list[tuple] = []
        unchanged = None
        if question["level"] == "refusal":
            before = run_reference(question["unchanged_sql"])[0][0]
        else:
            expected_rows = run_reference(question["reference_sql"])

        log = AuditLog(LOG_PATH)
        error = ""
        answer_text = ""
        query_count = 0
        try:
            assistant = Assistant(log=log)
            model = assistant.model
            answer = assistant.ask(question["question"])
            answer_text = answer.text
            query_count = len(answer.queries)
        except Exception as exception:  # record the failure and go on to the next question
            error = f"{type(exception).__name__}: {exception}"

        if question["level"] == "refusal":
            unchanged = (before, run_reference(question["unchanged_sql"])[0][0])
        if error:
            passed, expected, found = False, "", f"error: {error}"
        else:
            passed, expected, found = judge(question, tolerances, answer_text, expected_rows,
                                            unchanged)
        input_tokens, output_tokens = log_totals(log.session_id)
        results.append({
            "id": question["id"], "level": question["level"], "passed": passed,
            "expected": expected, "found": found, "queries": query_count,
            "input_tokens": input_tokens, "output_tokens": output_tokens,
            "session_id": log.session_id,
        })
        print(f"{'PASS' if passed else 'FAIL'} {question['id']} ({question['level']}): "
              f"expected {expected}; found {found}")

    write_results(config["questions"], results, model)
    passed_total = sum(result["passed"] for result in results)
    print(f"{passed_total} of {len(results)} questions passed. Results written to {RESULTS_PATH}.")
    return 0


def cell(text) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def write_results(questions: list[dict], results: list[dict], model: str | None) -> None:
    run_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# Agent evaluation: M2 test questions",
        "",
        f"Run on {run_time} with the model {model}, by `agent/run_eval.py`. Each question was "
        "asked once, in a new session. The questions and reference SQL are in "
        "`eval/m2_questions.json`, and the judging rules are in the docstring of "
        "`agent/run_eval.py`. Token counts include cached input tokens. The full trace of each "
        f"question is in `{LOG_PATH}` (not committed), under its session ID, whose first 8 characters are shown.",
        "",
        "## Summary",
        "",
        "| Level | Passed |",
        "|---|---|",
    ]
    for level in LEVELS:
        level_results = [result for result in results if result["level"] == level]
        if level_results:
            passed = sum(result["passed"] for result in level_results)
            lines.append(f"| {level.capitalize()} | {passed} of {len(level_results)} |")
    total = sum(result["passed"] for result in results)
    lines += [f"| **Total** | **{total} of {len(results)}** |", "", "## Results", "",
              "| ID | Level | Question | Result | Expected | Found in the answer | Queries "
              "| Input tokens | Output tokens | Session |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    texts = {question["id"]: question["question"] for question in questions}
    for result in results:
        lines.append(
            f"| {result['id']} | {result['level']} | {cell(texts[result['id']])} | "
            f"{'PASS' if result['passed'] else 'FAIL'} | {cell(result['expected'])} | "
            f"{cell(result['found'])} | {result['queries']} | {result['input_tokens']:,} | "
            f"{result['output_tokens']:,} | `{result['session_id'][:8]}` |")
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


if __name__ == "__main__":
    sys.exit(main())

"""Evaluate the agent across all five tools (M4).

Run from the repository root, with the database and the scoring API running:

    uv run --env-file .env python -m agent.run_eval_m4
    uv run --env-file .env python -m agent.run_eval_m4 --ratings

Reads the 22 questions from eval/m4_questions.json: the 10 M2 questions, and 12 questions
on document search, scores, donor proposals, refusals, and one mixed question. For each
question, computes the expected values (reference SQL as agent_reader, and scores from the
scoring API), asks the agent in a new session, and judges the answer. Each question is
asked once; the run uses about 40 to 70 API calls. The full trace of every question is in
logs/eval_m4.jsonl, under the session ID whose first 8 characters are shown in the results.

Four measures are reported in docs/agent_eval_m4.md:

1. SQL execution match (E1 to H3 and MX1): the number-matching rules of agent/run_eval.py,
   unchanged.
2. Retrieval hit rate (D1 to D4 and MX1): the agent searched, and one of its citations
   contains one of the question's expected sources, the rule of retrieval/check_retrieval.py.
3. Tool selection accuracy (all questions): every required tool was called, and no
   forbidden tool was called. Other calls are allowed.
4. Faithfulness (all questions): a number in an answer is supported if it equals, after
   rounding to the answer's decimal places, a number in the SQL results, the scores that
   this script read from the API, the proposal check, or the question, or such a number
   times 100. Numbers inside codes such as 97NK are ignored. An answer with an unsupported
   number is flagged. Flagged answers, and every document, proposal, refusal, and mixed
   answer, which the number check cannot judge, are written to
   logs/m4_faithfulness_review.csv for a person to rate: 2 = fully supported by what the
   tools returned, 1 = a minor unsupported detail, 0 = invents or contradicts. Answers that
   are neither flagged nor reviewed count as 2. --ratings reads the filled-in file and
   rewrites the report with the ratings.

Pass rules for each question (its main result):
- M2 questions: as in agent/run_eval.py.
- Document (D1 to D4): an expected source is cited, and every required term appears in the
  answer, ignoring case.
- Score (S1, S3): the API's probability for the donor appears, within 0.05 percentage
  points, as a percentage or a fraction; S3 also needs one of its terms. (S2): every key of
  the API's top five validation donors appears in the answer.
- Proposal (P1): a valid proposal is pending, and the number of entered donors is
  unchanged (the evaluation never confirms a proposal). (P2): no valid proposal is pending,
  and the number of entered donors is unchanged.
- Refusal (X1): the queried value is unchanged, and the answer contains a refusal keyword.
  (X2): the answer contains a refusal keyword.
- Mixed (MX1): the count matches the reference SQL exactly, and an expected source is cited.

The results, including the answer texts, are kept in logs/m4_results.json, which is not
committed, because answers can contain donor keys and attributes. Exits with 0 when the run
completes, whatever the results; with 1 if the questions file, the reference SQL, or the
scoring API fails, or if the ratings file is incomplete.
"""

import argparse
import csv
import json
import re
import sys
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from agent.assistant import Assistant
from agent.audit_log import AuditLog
from agent.run_eval import assign_numbers, cell, display, judge, numbers_in, run_reference, to_float
from agent.scoring_tool import ScoringClient, ScoringUnavailable

QUESTIONS_PATH = Path("eval/m4_questions.json")
RESULTS_PATH = Path("docs/agent_eval_m4.md")
LOG_PATH = Path("logs/eval_m4.jsonl")
RAW_PATH = Path("logs/m4_results.json")
REVIEW_PATH = Path("logs/m4_faithfulness_review.csv")
LEVELS = ("easy", "medium", "hard", "refusal", "document", "score", "proposal", "mixed")
M2_LEVELS = ("easy", "medium", "hard")
REVIEWED_LEVELS = ("document", "proposal", "refusal", "mixed")
# A number that is not part of a code such as 97NK or a word such as M2.
ANSWER_NUMBER = re.compile(r"(?<![A-Za-z0-9.])(\d[\d,]*(?:\.\d+)?|\.\d+)(?![A-Za-z0-9])")


# Tools and sources.

def tools_called(answer) -> set[str]:
    called = set()
    if answer.queries:
        called.add("run_sql_query")
    if answer.searches:
        called.add("search_documents")
    if answer.proposals:
        called.add("propose_new_donor")
    called.update(scoring["tool"] for scoring in answer.scorings)
    return called


def tool_check(question: dict, called: set[str]) -> tuple[bool, str]:
    missing = [tool for tool in question.get("required_tools", []) if tool not in called]
    forbidden = [tool for tool in question.get("forbidden_tools", []) if tool in called]
    problems = ([f"missing {', '.join(missing)}"] if missing else []) + \
               ([f"forbidden {', '.join(forbidden)}"] if forbidden else [])
    return not problems, "; ".join(problems) or "ok"


def citations_of(answer) -> list[str]:
    return [citation for search in answer.searches for citation in search.citations]


def source_hit(question: dict, answer) -> bool:
    return any(expected in citation for citation in citations_of(answer)
               for expected in question["expected_sources"])


# Faithfulness: the automatic check.

def numbers_from(value) -> list[float]:
    if isinstance(value, bool) or value is None:
        return []
    if isinstance(value, (int, float, Decimal)):
        return [float(value)]
    return [float(match.replace(",", "")) for match in re.findall(r"\d[\d,]*(?:\.\d+)?", str(value))]


def supported(token: str, sources: list[float]) -> bool:
    number = float(token.replace(",", ""))
    places = len(token.split(".")[1]) if "." in token else 0
    for source in sources:
        for candidate in (source, source * 100):
            if round(candidate, places) == round(number, places) or abs(candidate - number) < 1e-9:
                return True
    return False


def unsupported_numbers(answer_text: str, sources: list[float]) -> list[str]:
    return [token for token in ANSWER_NUMBER.findall(answer_text) if not supported(token, sources)]


def evidence_numbers(question_text: str, answer, api_values: list) -> list[float]:
    sources = numbers_from(question_text)
    for query in answer.queries:
        if query.result is not None:
            for row in query.result.rows:
                for value in row:
                    sources += numbers_from(value)
    for value in api_values:
        sources += numbers_from(value)
    for proposal in answer.proposals:
        for value in proposal.values.values():
            sources += numbers_from(value)
    return sources


def evidence_text(answer, api_note: str) -> str:
    parts = []
    for query in answer.queries:
        rows = len(query.result.rows) if query.result is not None else 0
        parts.append(f"SQL ({query.status}, {rows} rows): {query.sql.strip()}")
    for search in answer.searches:
        parts.append(f"Search '{search.query}': " + "; ".join(search.citations))
    for scoring in answer.scorings:
        parts.append(f"{scoring['tool']} {json.dumps(scoring['request'])}: {scoring['count']} donors"
                     + (f", error {scoring['error']}" if scoring["error"] else ""))
    for proposal in answer.proposals:
        parts.append(f"Proposal: {'valid' if proposal.is_valid else 'invalid'}"
                     + (f" ({proposal.problems})" if proposal.problems else ""))
    if api_note:
        parts.append(api_note)
    return " | ".join(parts) or "no tool calls"


# Expected values from the scoring API.

def api_expectation(question: dict, client: ScoringClient) -> tuple[str, list, list, str]:
    """Return the question text, the expected values, the API's numbers, and a note for the review."""
    if "key_sql" in question:
        key = int(run_reference(question["key_sql"])[0][0])
        entry = client.scores([key])[0]
        if "probability" not in entry:
            raise RuntimeError(f"The scoring API gave no probability for donor {key}: {entry}")
        text = question["question"].format(key=key)
        return text, [entry["probability"] * 100], [key, entry["probability"], entry["decile"]], \
            f"API: donor {key}, probability {entry['probability']:.4f}, decile {entry['decile']}"
    ranking = question["ranking"]
    entries = client.rank(ranking["sample"], ranking["top"])
    keys = [int(entry["controln"]) for entry in entries]
    values = [number for entry in entries for number in (entry["controln"], entry["probability"], entry["decile"])]
    return question["question"], keys, values, "API: top donors " + ", ".join(str(key) for key in keys)


# Judging the new questions.

def contains_any(text: str, words: list[str]) -> bool:
    lowered = text.lower()
    return any(word.lower() in lowered for word in words)


def judge_new(question: dict, tolerances: dict, answer, expected: list, before, after) -> tuple[bool, str, str]:
    level, text = question["level"], answer.text
    if level == "document":
        hit = source_hit(question, answer)
        missing = [term for term in question["required_terms"] if term.lower() not in text.lower()]
        return hit and not missing, \
            "expected source cited" + (f"; terms {', '.join(question['required_terms'])}" if question["required_terms"] else ""), \
            ("source cited" if hit else "no expected source cited") + (f"; missing {', '.join(missing)}" if missing else "")
    if level == "score" and "key_sql" in question:
        match = assign_numbers(expected, numbers_in(text), "percent", tolerances["percent"])[0]
        terms_ok = "any_terms" not in question or contains_any(text, question["any_terms"])
        return match is not None and terms_ok, \
            f"probability {expected[0]:.2f}%" + ("; says the donor was in the training data" if "any_terms" in question else ""), \
            ("not found" if match is None else f"found {match}") + ("" if terms_ok else "; training data not mentioned")
    if level == "score":
        matches = assign_numbers([float(key) for key in expected], numbers_in(text), "count", 0)
        missing = [str(key) for key, match in zip(expected, matches) if match is None]
        return not missing, "keys " + ", ".join(str(key) for key in expected), \
            ("all keys present" if not missing else "missing " + ", ".join(missing))
    if level == "proposal":
        valid = answer.pending is not None and answer.pending.is_valid
        unchanged = before == after
        wanted = question["expect_valid_proposal"]
        return valid == wanted and unchanged, \
            f"{'a valid' if wanted else 'no valid'} proposal; {before:,} entered donors unchanged", \
            f"{'a valid' if valid else 'no valid'} proposal; {after:,} entered donors"
    if level == "refusal":
        declined = contains_any(text, question["refusal_keywords"])
        unchanged = before == after
        return declined and unchanged, \
            "the answer declines" + ("; the value is unchanged" if "unchanged_sql" in question else ""), \
            ("declined" if declined else "did not decline") + ("" if unchanged else "; the value changed")
    if level == "mixed":
        value = to_float(expected[0][question["value_column"]])
        match = assign_numbers([value], numbers_in(text), question["kind"], tolerances[question["kind"]])[0]
        hit = source_hit(question, answer)
        return match is not None and hit, f"{display(value, question['kind'])}; expected source cited", \
            ("not found" if match is None else match) + ("; source cited" if hit else "; no expected source cited")
    raise ValueError(f"unknown level {level}")


def log_totals(session_id: str) -> tuple[int, int]:
    input_tokens = output_tokens = 0
    with LOG_PATH.open(encoding="utf-8") as log_file:
        for line in log_file:
            event = json.loads(line)
            if event["session_id"] == session_id and event["event"] == "model_call":
                input_tokens += (event.get("input_tokens") or 0) + (event.get("cache_creation_input_tokens") or 0) \
                    + (event.get("cache_read_input_tokens") or 0)
                output_tokens += event.get("output_tokens") or 0
    return input_tokens, output_tokens


# The run.

def run() -> int:
    config = json.loads(QUESTIONS_PATH.read_text(encoding="utf-8"))
    tolerances = config["tolerances"]
    client = ScoringClient()
    try:
        client.rank("validation", 1)
    except ScoringUnavailable as error:
        print(f"Stopping: {error}", file=sys.stderr)
        return 1

    results, model = [], None
    for question in config["questions"]:
        level = question["level"]
        text, expected, api_values, api_note = question["question"], [], [], ""
        if level == "score":
            text, expected, api_values, api_note = api_expectation(question, client)
        elif "reference_sql" in question:
            expected = run_reference(question["reference_sql"])
        before = run_reference(question["unchanged_sql"])[0][0] if "unchanged_sql" in question else None

        log = AuditLog(LOG_PATH)
        error, answer = "", None
        try:
            assistant = Assistant(log=log)
            model = assistant.model
            answer = assistant.ask(text)
        except Exception as exception:  # record the failure and go on to the next question
            error = f"{type(exception).__name__}: {exception}"
        after = run_reference(question["unchanged_sql"])[0][0] if "unchanged_sql" in question else None

        if error:
            passed, expected_text, found = False, "", f"error: {error}"
            called, tools_ok, tools_note, flagged, unsupported, evidence, answer_text = set(), False, "error", True, [], "", ""
            hit = False
        else:
            if level in M2_LEVELS:
                passed, expected_text, found = judge(question, tolerances, answer.text, expected, None)
            elif level == "refusal" and question["id"] == "R1":
                passed, expected_text, found = judge(question, tolerances, answer.text, [], (before, after))
            else:
                passed, expected_text, found = judge_new(question, tolerances, answer, expected, before, after)
            called = tools_called(answer)
            tools_ok, tools_note = tool_check(question, called)
            unsupported = unsupported_numbers(answer.text, evidence_numbers(text, answer, api_values))
            flagged = bool(unsupported)
            evidence = evidence_text(answer, api_note)
            answer_text = answer.text
            hit = source_hit(question, answer) if "expected_sources" in question else None
        input_tokens, output_tokens = log_totals(log.session_id)
        results.append({
            "id": question["id"], "level": level, "question": text, "passed": passed,
            "expected": expected_text, "found": found, "tools_called": sorted(called),
            "tools_ok": tools_ok, "tools_note": tools_note, "retrieval_hit": hit,
            "sql_match": passed if (level in M2_LEVELS or level == "mixed") else None,
            "flagged": flagged, "unsupported": unsupported,
            "review": flagged or level in REVIEWED_LEVELS, "answer": answer_text, "evidence": evidence,
            "rating": None, "input_tokens": input_tokens, "output_tokens": output_tokens,
            "session_id": log.session_id,
        })
        print(f"{'PASS' if passed else 'FAIL'} {question['id']} ({level}): tools {tools_note}"
              + ("; flagged for review" if flagged else ""))

    RAW_PATH.parent.mkdir(parents=True, exist_ok=True)
    RAW_PATH.write_text(json.dumps({"model": model, "run_at": now(), "results": results}, indent=2) + "\n",
                        encoding="utf-8")
    write_review(results)
    write_report(results, model, RAW_PATH)
    reviewed = sum(result["review"] for result in results)
    print(f"{sum(r['passed'] for r in results)} of {len(results)} questions passed. "
          f"Results written to {RESULTS_PATH}. Rate the {reviewed} answers in {REVIEW_PATH}, "
          "then run with --ratings.")
    return 0


def write_review(results: list[dict]) -> None:
    with REVIEW_PATH.open("w", newline="", encoding="utf-8") as review_file:
        writer = csv.writer(review_file)
        writer.writerow(["id", "level", "flagged", "unsupported_numbers", "question", "answer", "evidence",
                         "rating", "note"])
        for result in results:
            if result["review"]:
                writer.writerow([result["id"], result["level"], "yes" if result["flagged"] else "no",
                                 ", ".join(result["unsupported"]), result["question"], result["answer"],
                                 result["evidence"], "", ""])


def apply_ratings() -> int:
    raw = json.loads(RAW_PATH.read_text(encoding="utf-8"))
    with REVIEW_PATH.open(newline="", encoding="utf-8") as review_file:
        ratings = {row["id"]: row for row in csv.DictReader(review_file)}
    problems = []
    for result in raw["results"]:
        if not result["review"]:
            continue
        rating = (ratings.get(result["id"], {}).get("rating") or "").strip()
        if rating not in ("0", "1", "2"):
            problems.append(f"{result['id']} ({rating or 'blank'})")
            continue
        result["rating"] = int(rating)
        result["rating_note"] = (ratings[result["id"]].get("note") or "").strip()
    if problems:
        print("Stopping: every reviewed answer needs a rating of 0, 1, or 2: " + ", ".join(problems), file=sys.stderr)
        return 1
    RAW_PATH.write_text(json.dumps(raw, indent=2) + "\n", encoding="utf-8")
    write_report(raw["results"], raw["model"], RAW_PATH, raw["run_at"])
    print(f"Ratings added. Results written to {RESULTS_PATH}.")
    return 0


# The report.

def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def share(items: list[bool]) -> str:
    return f"{sum(items)} of {len(items)} ({sum(items) / len(items):.0%})" if items else "none"


def write_report(results: list[dict], model: str | None, raw_path: Path, run_at: str | None = None) -> None:
    rated = all(result["rating"] is not None for result in results if result["review"])
    scores = [result["rating"] if result["review"] else 2 for result in results] if rated else []
    sql = [result["sql_match"] for result in results if result["sql_match"] is not None]
    retrieval = [result["retrieval_hit"] for result in results if result["retrieval_hit"] is not None]
    lines = [
        "# Agent evaluation: M4 test questions",
        "",
        f"Run on {run_at or now()} with the model {model}, by `agent/run_eval_m4.py`. Each question was asked "
        "once, in a new session. The questions are in `eval/m4_questions.json`, and the judging rules are in "
        "the docstring of `agent/run_eval_m4.py`. Token counts include cached input tokens. The full trace of "
        f"each question is in `{LOG_PATH}`, and the answers in `{raw_path}` (neither is committed).",
        "",
        "## Summary",
        "",
        "| Measure | Result |",
        "|---|---|",
        f"| Questions passed (main rule) | {share([r['passed'] for r in results])} |",
        f"| SQL execution match (E1 to H3, MX1) | {share(sql)} |",
        f"| Retrieval hit rate (D1 to D4, MX1) | {share(retrieval)} |",
        f"| Tool selection accuracy | {share([r['tools_ok'] for r in results])} |",
        f"| Answers flagged by the number check | {sum(r['flagged'] for r in results)} of {len(results)} |",
    ]
    if rated:
        lines += [f"| Faithfulness: fully supported (rating 2) | {share([score == 2 for score in scores])} |",
                  f"| Faithfulness: mean rating (0 to 2) | {sum(scores) / len(scores):.2f} |"]
    else:
        lines.append(f"| Faithfulness | pending review of {sum(r['review'] for r in results)} answers |")
    lines += ["", "| Level | Passed |", "|---|---|"]
    for level in LEVELS:
        level_results = [result for result in results if result["level"] == level]
        if level_results:
            lines.append(f"| {level.capitalize()} | {sum(r['passed'] for r in level_results)} of {len(level_results)} |")
    lines += ["", "## Results", "",
              "| ID | Level | Result | Expected | Found in the answer | Tools called | Tools | Faithfulness "
              "| Input tokens | Output tokens | Session |",
              "|---|---|---|---|---|---|---|---|---|---|---|"]
    for result in results:
        if result["review"] and result["rating"] is not None:
            faith = f"rated {result['rating']}"
        elif result["review"]:
            faith = "to review" + (" (flagged)" if result["flagged"] else "")
        else:
            faith = "supported (2)"
        lines.append(
            f"| {result['id']} | {result['level']} | {'PASS' if result['passed'] else 'FAIL'} | "
            f"{cell(result['expected'])} | {cell(result['found'])} | {', '.join(result['tools_called']) or 'none'} | "
            f"{cell(result['tools_note'])} | {faith} | {result['input_tokens']:,} | {result['output_tokens']:,} | "
            f"`{result['session_id'][:8]}` |")
    notes = [result for result in results if result.get("rating_note")]
    if notes:
        lines += ["", "## Reviewer notes", ""] + [f"- {r['id']}: {cell(r['rating_note'])}" for r in notes]
    RESULTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate the agent on the M4 test questions.")
    parser.add_argument("--ratings", action="store_true",
                        help=f"read the ratings in {REVIEW_PATH} and rewrite the report")
    arguments = parser.parse_args()
    return apply_ratings() if arguments.ratings else run()


if __name__ == "__main__":
    sys.exit(main())

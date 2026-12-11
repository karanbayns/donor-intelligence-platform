"""Check that the Streamlit application and each of its pages render without an error (M5).

Run from the repository root, with the database running:

    uv run --env-file .env python app/check_app.py

Uses Streamlit's own test tool (streamlit.testing.v1.AppTest), which runs the application
headless, in this process. It runs the whole application once, which opens the default
page (Ask) and the sidebar, and then each page function of app/app.py on its own, so that
every page is tested. The Rankings, Donor lookup, and Model results pages are run twice:
once with the scoring API at its usual address, and once with an address where nothing
listens, to check that the pages explain a missing API instead of failing. The Ask page
starts the agent but is never sent a question, so the check makes no call to the Claude
API; it checks that the 4 example questions are shown, without clicking them.

The rating of document passages (docs/decisions.md, D17) is checked on the Ask page with a
prepared conversation: one answer with one search of two passages, and a stand-in for the
agent, so no question is sent and no Claude API call is made. The check rates the first
passage, runs the page once more without a new rating, and checks that the feedback file
then holds exactly one row, with the right values. The ratings go to a temporary file set
by RETRIEVAL_FEEDBACK_PATH, so logs/retrieval_feedback.csv is not changed.

Prints PASS or FAIL only. Exits with 1 if a check fails.
"""

import csv
import os
import sys
import tempfile
from pathlib import Path

APP_FILE = Path(__file__).resolve().parent / "app.py"
sys.path.insert(0, str(APP_FILE.parents[1]))

from streamlit.testing.v1 import AppTest  # noqa: E402

from agent.db import connect  # noqa: E402

UNREACHABLE = "http://127.0.0.1:9"  # the discard port: nothing answers there
TIMEOUT_SECONDS = 120
results: list[tuple[bool, str, str]] = []


def run_one_page(app_file: str, page: str) -> None:
    """Load app/app.py without starting its navigation, and run one page function.

    AppTest runs this function's source as a script, so it imports everything it needs.
    """
    import importlib.util

    spec = importlib.util.spec_from_file_location("donor_app", app_file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    getattr(module, page)()


def record(name: str, passed: bool, detail: str = "") -> None:
    results.append((passed, name, detail))


def errors(test: AppTest) -> str:
    return "; ".join(str(item.value)[:120] for item in test.exception)


def page_test(page: str) -> AppTest:
    test = AppTest.from_function(run_one_page, args=(str(APP_FILE), page), default_timeout=TIMEOUT_SECONDS)
    test.run()
    return test


class StandInAssistant:
    """Takes the place of the agent on the Ask page, so that no question reaches the Claude API."""

    pending = None


def check_rating() -> None:
    """Rate one passage on a prepared conversation, and check that exactly one row is written."""
    from agent.assistant import Answer
    from agent.search_tool import SearchRecord

    citations = ["docs/decisions.md > D12: Document retrieval (M3)", "DATA.md > Usage terms"]
    answer = Answer(question="How does the document search work?", text="A prepared answer.",
                    searches=[SearchRecord(query="document search method", citations=citations)])
    turn = {"question": answer.question, "answer": answer, "session_id": "check-session", "question_number": 1}
    previous = os.environ.get("RETRIEVAL_FEEDBACK_PATH")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "retrieval_feedback.csv"
        os.environ["RETRIEVAL_FEEDBACK_PATH"] = str(path)
        try:
            test = AppTest.from_function(run_one_page, args=(str(APP_FILE), "ask_page"),
                                         default_timeout=TIMEOUT_SECONDS)
            test.session_state["assistant"] = StandInAssistant()
            test.session_state["turns"] = [turn]
            test.run()
            record("The Ask page shows a rating for each passage of a search",
                   not test.exception and len(test.feedback) == len(citations), errors(test))
            if len(test.feedback) != len(citations):
                return
            test.feedback[0].set_value(1).run()
            test.run()  # a run without a new rating must not write another row
            rows = list(csv.DictReader(path.read_text(encoding="utf-8").splitlines())) if path.exists() else []
            expected = {"session_id": "check-session", "question_number": "1", "search_number": "1",
                        "search_query": "document search method", "rank": "1", "citation": citations[0],
                        "rating": "1"}
            passed = (not test.exception and len(rows) == 1
                      and all(rows[0].get(name) == value for name, value in expected.items()))
            record("Rating a passage writes exactly one row, with the rating and the passage's citation",
                   passed, "" if passed else (errors(test) or f"{len(rows)} row(s) written"))
        finally:
            if previous is None:
                os.environ.pop("RETRIEVAL_FEEDBACK_PATH", None)
            else:
                os.environ["RETRIEVAL_FEEDBACK_PATH"] = previous


def validation_key() -> int:
    connection = connect()
    try:
        cursor = connection.cursor()
        cursor.execute("SELECT TOP (1) controln FROM mart.donor_profile WHERE sample = 'validation' ORDER BY controln;")
        return int(cursor.fetchone()[0])
    finally:
        connection.close()


def main() -> int:
    key = validation_key()
    usual = os.environ.get("SCORING_API_URL")

    test = AppTest.from_file(str(APP_FILE), default_timeout=TIMEOUT_SECONDS)
    test.run()
    record("The application starts, with the sidebar and the Ask page", not test.exception
           and len(test.chat_input) == 1 and len(test.sidebar.success) + len(test.sidebar.warning)
           + len(test.sidebar.error) >= 2, errors(test))
    examples = [button for button in test.button if (button.key or "").startswith("example_")]
    record("On an empty conversation, the Ask page shows the 4 example questions", len(examples) == 4)
    check_rating()

    for label, address in (("with the API at its usual address", usual), ("with no API", UNREACHABLE)):
        if address:
            os.environ["SCORING_API_URL"] = address
        else:
            os.environ.pop("SCORING_API_URL", None)
        for page in ("rankings_page", "results_page"):
            test = page_test(page)
            record(f"{page} renders {label}", not test.exception, errors(test))
        test = page_test("donor_page")
        test.number_input[0].set_value(key).run()
        record(f"donor_page shows donor {key} {label}", not test.exception and len(test.dataframe) >= 1, errors(test))
        if address == UNREACHABLE:
            test = page_test("rankings_page")
            texts = " ".join(str(item.value) for item in test.warning)
            record("Without the API, rankings_page says the API is not running and how to start it",
                   "not running" in texts and "uvicorn" in texts)
    if usual:
        os.environ["SCORING_API_URL"] = usual
    else:
        os.environ.pop("SCORING_API_URL", None)

    failed = 0
    for passed, name, detail in results:
        failed += not passed
        print(f"{'PASS' if passed else 'FAIL'} {name}" + (f" ({detail})" if detail else ""))
    if failed:
        print(f"{failed} check(s) failed.", file=sys.stderr)
        return 1
    print("The application and every page render.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

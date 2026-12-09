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
API; it checks that the 4 example questions are shown, without clicking them. Prints PASS
or FAIL only. Exits with 1 if a check fails.
"""

import os
import sys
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

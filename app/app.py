"""The Donor Intelligence Platform's Streamlit application (M5).

Run from the repository root, with the database and the scoring API running:

    uv run --env-file .env streamlit run app/app.py

Four pages, each a function in this file:

- Ask: a conversation with the agent, with the SQL, documents, and scores behind each
  answer, a thumbs up or down for each passage found, and Add donor and Cancel buttons
  for a proposed donor.
- Rankings: the donors of one sample with the highest scores, from the scoring API.
- Donor lookup: one donor's score and main attributes.
- Model results: the selected model, the cross-validation and test results, the charts,
  and the model card.

The application reuses the project's code rather than reimplementing it
(docs/decisions.md, D15): questions go to agent.assistant.Assistant, scores come from the
scoring API through agent.scoring_tool.ScoringClient, so no model library is loaded here
(D10, D14), and donor attributes are read as agent_reader. It listens on 127.0.0.1 only,
as set in .streamlit/config.toml, because it can add donors and has no login.

The look (light and dark themes, burgundy accent, sans-serif font) is set in
.streamlit/config.toml; viewers choose light or dark in the settings menu. If
app/assets/uci_ml_repository_logo.svg exists, it is shown as the logo at the top of the
sidebar, linked to the dataset's DOI; without it, the application runs as before.

On the Ask page, each passage returned by a document search can be rated relevant or not
relevant with a thumbs up or down (docs/decisions.md, D17). Each rating, and each change
or removal of one, appends one row to logs/retrieval_feedback.csv, which is ignored by
git, for an offline calculation of precision@k. A row holds the session ID and question
number of the agent's log (logs/agent.jsonl), the search number within the answer, the
search query, the passage's rank and citation, and the rating: 1 for relevant, 0 for not
relevant, and empty when the rating was removed. For each session, question, search, and
rank, the latest row is the one that counts. Passage texts and answers are not saved. The
environment variable RETRIEVAL_FEEDBACK_PATH sets another file, which app/check_app.py
uses to test the rating without changing the real file.

The navigation runs only when Streamlit starts this file, so that app/check_app.py can load
the file and run each page function on its own.
"""

import csv
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# Streamlit puts only this file's folder on the import path; the repository root is added
# so that the agent and the scoring client can be imported.
REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import httpx  # noqa: E402
import pandas as pd  # noqa: E402
import streamlit as st  # noqa: E402

from agent.scoring_tool import START_COMMAND, ScoringClient, ScoringUnavailable  # noqa: E402

DOCS = REPO_ROOT / "docs"
DATA_DOI = "https://doi.org/10.24432/C5401H"  # the dataset citation in README.md
LOGO = REPO_ROOT / "app" / "assets" / "uci_ml_repository_logo.svg"  # optional
# Shown while a conversation is empty; clicking one asks it as if typed. The first three
# use SQL and the last uses document search; none needs the scoring API.
EXAMPLE_QUESTIONS = (
    "How many donors are in each sample?",
    "What is the response rate to the 97NK mailing in the learning sample?",
    "Which five states have the most learning-sample donors, and what is each state's response rate?",
    "What does the RFA code mean, according to the data dictionary?",
)
MODELS = REPO_ROOT / "models"
FEEDBACK_PATH = Path(os.environ.get("RETRIEVAL_FEEDBACK_PATH", REPO_ROOT / "logs" / "retrieval_feedback.csv"))
FEEDBACK_COLUMNS = ("time", "session_id", "question_number", "search_number", "search_query", "rank",
                    "citation", "rating")
PROFILE_COLUMNS = {"sample": "Sample", "state": "State", "gender": "Gender", "age": "Age",
                   "homeownr": "Home owner", "income": "Income category", "first_gift_date": "First gift",
                   "last_gift_date": "Most recent gift", "last_gift_amount": "Most recent gift amount ($)",
                   "max_gift_amount": "Largest gift amount ($)"}


# Helpers.

def database_status() -> tuple[bool, str]:
    """Whether agent_reader can connect, with a short message."""
    from agent.db import connect
    try:
        connection = connect()
        try:
            cursor = connection.cursor()
            cursor.execute("SELECT 1;")
            cursor.fetchone()
        finally:
            connection.close()
        return True, "Database reachable"
    except Exception as error:  # report any failure as a status, not as a crash
        return False, f"Database not reachable ({type(error).__name__})"


def api_health() -> dict | None:
    """The scoring API's health report, or None if it is not running."""
    try:
        reply = httpx.get(f"{ScoringClient().base_url}/health", timeout=2)
        return reply.json() if reply.status_code == 200 else None
    except httpx.HTTPError:
        return None


def api_missing_message() -> str:
    return f"The scoring API is not running. Start it in another terminal with: `{START_COMMAND}`"


def code_span(text: str) -> str:
    """Text in a Markdown code span, fenced long enough to survive backticks inside it.

    A citation can carry backticks, as in a heading named Blank `AGE` values, which would
    end a single-backtick span early and leave stray characters on the page.
    """
    longest = max((len(run) for run in re.findall(r"`+", text)), default=0)
    if not longest:
        return f"`{text}`"
    fence = "`" * (longest + 1)  # the spaces are stripped when the span is rendered
    return f"{fence} {text} {fence}"


def markdown_without_images(path: Path) -> str:
    """A generated report without its image lines, which Streamlit cannot resolve from Markdown."""
    return "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("!["))


def save_rating(widget_key: str, row: dict) -> None:
    """Append one passage rating to the feedback file; called when a thumbs widget changes (D17)."""
    rating = st.session_state.get(widget_key)  # 1 thumbs up, 0 thumbs down, None removed
    record = {"time": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), **row,
              "rating": "" if rating is None else int(rating)}
    FEEDBACK_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_header = not FEEDBACK_PATH.exists() or FEEDBACK_PATH.stat().st_size == 0
    with FEEDBACK_PATH.open("a", newline="", encoding="utf-8") as feedback_file:
        writer = csv.DictWriter(feedback_file, fieldnames=FEEDBACK_COLUMNS)
        if write_header:
            writer.writeheader()
        writer.writerow(record)


# Ask.

def show_citations(search, search_number: int, turn: dict | None) -> None:
    """The passages of one search in rank order, each with a thumbs widget when the turn can be rated."""
    rateable = turn is not None and "session_id" in turn and "question_number" in turn
    for rank, citation in enumerate(search.citations, start=1):
        if not rateable:
            st.markdown(f"- {code_span(citation)}")
            continue
        text, rating = st.columns([6, 1], vertical_alignment="center")
        text.markdown(f"{rank}. {code_span(citation)}")
        widget_key = f"rating_{turn['session_id']}_{turn['question_number']}_{search_number}_{rank}"
        row = {"session_id": turn["session_id"], "question_number": turn["question_number"],
               "search_number": search_number, "search_query": search.query, "rank": rank,
               "citation": citation}
        with rating:
            st.feedback("thumbs", key=widget_key, on_change=save_rating, args=(widget_key, row))


def show_details(answer, turn: dict | None = None) -> None:
    if answer.queries:
        with st.expander(f"SQL ({len(answer.queries)})"):
            for query in answer.queries:
                outcome = (f"{len(query.result.rows)} rows" + (", truncated" if query.result.truncated else "")
                           if query.result is not None else f"{query.status}: {query.error}")
                st.caption(outcome)
                st.code(query.sql.strip(), language="sql")
    if answer.searches:
        with st.expander(f"Documents searched ({len(answer.searches)})"):
            if turn is not None and any(search.citations for search in answer.searches):
                st.caption("Is each passage relevant to its search? Your ratings are saved for evaluating "
                           "the document search.")
            for search_number, search in enumerate(answer.searches, start=1):
                st.markdown(f"**{search.query}**")
                if search.error:
                    st.warning(search.error)
                show_citations(search, search_number, turn)
                if search.stale:
                    st.caption("Changed since the index was built: " + ", ".join(search.stale))
    if answer.scorings:
        with st.expander(f"Scores requested ({len(answer.scorings)})"):
            for scoring in answer.scorings:
                outcome = (f"failed: {scoring['error']}" if scoring["error"]
                           else f"{scoring['count']} donors, model version {', '.join(scoring['versions']) or 'none'}")
                st.markdown(f"`{scoring['tool']}` {json.dumps(scoring['request'])}: {outcome}")


def show_proposal(assistant) -> None:
    """A proposed donor, with Add donor and Cancel. A possible duplicate needs a ticked checkbox first (D7)."""
    from agent.ask import describe
    from agent.donor_entry import DonorNotAdded

    proposal = assistant.pending
    with st.container(border=True):
        st.markdown("**Proposed donor. Nothing has been added yet.**")
        st.markdown(describe(proposal))
        keys = ", ".join(str(key) for key in proposal.duplicate_keys)
        confirmed = True
        if proposal.duplicate_count:
            more = proposal.duplicate_count - len(proposal.duplicate_keys)
            st.warning(f"Possible duplicates: {proposal.duplicate_count} donor(s) with the same ZIP code, "
                       f"birth date, and gender: {keys}" + (f", and {more} more" if more > 0 else ""))
            confirmed = st.checkbox(f"Add it even though it may duplicate donor(s) {keys}")
        add, cancel = st.columns(2)
        if add.button("Add donor", type="primary", disabled=not confirmed, width="stretch"):
            try:
                key = assistant.decide(add=True, confirm_duplicates=proposal.duplicate_count > 0)
                st.session_state.turns[-1]["decision"] = f"Added donor {key}."
            except DonorNotAdded as error:
                st.session_state.turns[-1]["decision"] = f"Not added: {error}"
            st.rerun()
        if cancel.button("Cancel", width="stretch"):
            assistant.decide(add=False)
            st.session_state.turns[-1]["decision"] = "Cancelled. Nothing was added."
            st.rerun()


def ask_page() -> None:
    """A conversation with the agent; one Assistant per browser session, logged to logs/agent.jsonl."""
    from agent.assistant import Assistant

    st.title("Ask")
    st.caption("Questions about the donor data, the project documents, or donors' scores. "
               "You can also ask the agent to add a fictional donor.")
    if "assistant" not in st.session_state:
        try:
            st.session_state.assistant = Assistant()
        except Exception as error:  # the database or the API key may be missing
            st.error(f"The agent could not start: {type(error).__name__}: {error}")
            return
        st.session_state.turns = []
    assistant = st.session_state.assistant

    if st.button("New conversation"):
        for name in ("assistant", "turns"):
            st.session_state.pop(name, None)
        st.rerun()
    for turn in st.session_state.turns:
        st.chat_message("user").markdown(turn["question"])
        with st.chat_message("assistant"):
            st.markdown(turn["answer"].text)
            show_details(turn["answer"], turn)
            if turn.get("decision"):
                st.info(turn["decision"])
    if assistant.pending is not None:
        show_proposal(assistant)

    clicked = None
    if not st.session_state.turns and assistant.pending is None:
        st.markdown("**Try an example question**")
        columns = st.columns(2)
        for index, text in enumerate(EXAMPLE_QUESTIONS):
            if columns[index % 2].button(text, key=f"example_{index}", width="stretch"):
                clicked = text

    # While a proposal is open, the question box is disabled, so that every proposal gets a decision.
    question = st.chat_input("Ask about the donor data, the documents, or the scores",
                             disabled=assistant.pending is not None) or clicked
    if question:
        with st.spinner("Working on it..."):
            try:
                answer = assistant.ask(question)
            except Exception as error:  # show the failure; the conversation stays usable
                st.error(f"The question could not be answered: {type(error).__name__}: {error}")
                return
        # The session ID and question number match logs/agent.jsonl, so ratings can be linked to it.
        st.session_state.turns.append({"question": question, "answer": answer,
                                       "session_id": assistant.log.session_id,
                                       "question_number": assistant.question_number})
        st.rerun()


# Rankings.

def rankings_page() -> None:
    """The donors of one sample with the highest scores, from the scoring API, with a CSV download."""
    st.title("Rankings")
    st.caption("The donors most likely to respond to the 97NK mailing, according to the selected model.")
    left, right = st.columns(2)
    sample = left.selectbox("Sample", ["validation", "learning"],
                            help="Validation donors were not used in training, so their scores are out-of-sample.")
    top = right.number_input("Number of donors", min_value=1, max_value=1000, value=100, step=10)
    if sample == "learning":
        st.info("Learning-sample donors were used to train the model, so their scores are in-sample.")
    try:
        scores = ScoringClient().rank(sample, int(top))
    except ScoringUnavailable:
        st.warning(api_missing_message())
        return

    table = pd.DataFrame(scores)
    table.insert(0, "rank", range(1, len(table) + 1))
    first = scores[0]
    columns = st.columns(3)
    columns[0].metric("Model", first["model"], first["model_version"])
    columns[1].metric("Donors shown", f"{len(table):,}")
    columns[2].metric("Mailed under the rule (D11)", f"{int(table['mail'].sum()):,} of {len(table):,}")
    shown = table[["rank", "controln", "probability", "decile", "mail", "in_training_data"]].rename(columns={
        "controln": "donor key", "probability": "probability of responding", "mail": "mailed under the rule",
        "in_training_data": "in training data"})
    st.dataframe(shown, hide_index=True, width="stretch",
                 column_config={"probability of responding": st.column_config.NumberColumn(format="percent")})
    st.download_button("Download as CSV", table.to_csv(index=False).encode("utf-8"),
                       file_name=f"ranking_{sample}_top{len(table)}.csv", mime="text/csv")


# Donor lookup.

def donor_page() -> None:
    """One donor's score from the scoring API, and main attributes from mart.donor_profile, read as agent_reader."""
    from agent.db import connect

    st.title("Donor lookup")
    key = st.number_input("Donor key (controln)", min_value=1, step=1, value=None, placeholder="For example, 95515")
    if key is None:
        return
    key = int(key)
    connection = connect()
    try:
        cursor = connection.cursor(as_dict=True)
        cursor.execute(f"SELECT {', '.join(PROFILE_COLUMNS)} FROM mart.donor_profile WHERE controln = %s;", (key,))
        profile = cursor.fetchone()
    finally:
        connection.close()
    if profile is None:
        st.warning(f"No donor has the key {key}.")
        return

    score_column, profile_column = st.columns(2)
    with score_column:
        st.subheader("Score")
        try:
            entry = ScoringClient().scores([key])[0]
        except ScoringUnavailable:
            st.warning(api_missing_message())
            entry = None
        if entry and "error" in entry:
            st.info(entry["error"])
        elif entry:
            st.metric("Probability of responding to the 97NK mailing", f"{entry['probability']:.2%}")
            st.markdown(f"- Decile within the {entry['sample']} sample: **{entry['decile']}** (1 = highest scores)\n"
                        f"- Mailed under the rule of D11: **{'yes' if entry['mail'] else 'no'}**\n"
                        f"- Model: {entry['model']}, version {entry['model_version']}")
            if entry["in_training_data"]:
                st.caption("This donor is in the learning sample, which trained the model, so the score is in-sample.")
    with profile_column:
        st.subheader("Attributes")
        rows = [{"attribute": label, "value": "" if profile[name] is None else str(profile[name])}
                for name, label in PROFILE_COLUMNS.items()]
        st.dataframe(rows, hide_index=True, width="stretch")


# Model results.

def results_page() -> None:
    """The selection, the cross-validation and test results, the charts, and the model card, from generated files."""
    st.title("Model results")
    selection_path = MODELS / "selected_model.json"
    if selection_path.exists():
        selection = json.loads(selection_path.read_text(encoding="utf-8"))
        st.markdown(f"**Selected model:** {selection['model']}, version {selection['version']}, "
                    f"chosen by the highest mean cross-validated ROC AUC "
                    f"({selection['cross_validated_roc_auc']:.4f}).")
    else:
        st.info("No model has been selected yet: train all four models with model/train.py.")
    health = api_health()
    if health:
        st.caption(f"The scoring API is serving {health['model']} version {health['model_version']}, "
                   f"with a mailing cut-off of {health['mailing_threshold']:.2%}.")

    cv_tab, test_tab, card_tab = st.tabs(["Cross-validation", "Test set", "Model card"])
    with cv_tab:
        path = DOCS / "model_cv.md"
        if path.exists():
            st.markdown(markdown_without_images(path))
        else:
            st.info("docs/model_cv.md does not exist yet: run model/train.py.")
    with test_tab:
        path = DOCS / "model_evaluation.md"
        if path.exists():
            st.markdown(markdown_without_images(path))
            for name, caption in (("lift_by_decile.png", "Response rate by score decile"),
                                  ("calibration.png", "Calibration"),
                                  ("profit_curve.png", "Net profit as more donors are mailed")):
                figure = DOCS / "figures" / name
                if figure.exists():
                    st.image(str(figure), caption=caption)
        else:
            st.info("docs/model_evaluation.md does not exist yet: the test evaluation has not run (model/evaluate.py).")
    with card_tab:
        path = DOCS / "model_card.md"
        if path.exists():
            st.markdown(path.read_text(encoding="utf-8"))
        else:
            st.info("docs/model_card.md does not exist yet.")


# The application.

def sidebar() -> None:
    with st.sidebar:
        st.markdown("**Donor Intelligence Platform**")
        st.caption("This application is a demonstration built on public data and is not intended to inform "
                   "decisions about people.")
        st.caption(f"Data: KDD Cup 1998, UCI Machine Learning Repository ([doi.org/10.24432/C5401H]({DATA_DOI}))")
        reachable, message = database_status()
        (st.success if reachable else st.error)(message)
        health = api_health()
        if health:
            st.success(f"Scoring API: {health['model']} version {health['model_version']}")
        else:
            st.warning("Scoring API not running")


PAGES = {"ask_page": "Ask", "rankings_page": "Rankings", "donor_page": "Donor lookup", "results_page": "Model results"}


def main() -> None:
    st.set_page_config(page_title="Donor Intelligence Platform", layout="wide")
    if LOGO.exists():
        st.logo(str(LOGO), size="large", link=DATA_DOI)
    navigation = st.navigation([st.Page(ask_page, title="Ask", icon=":material/chat:", default=True),
                                st.Page(rankings_page, title="Rankings", icon=":material/leaderboard:"),
                                st.Page(donor_page, title="Donor lookup", icon=":material/person_search:"),
                                st.Page(results_page, title="Model results", icon=":material/insights:")])
    sidebar()
    navigation.run()


if __name__ == "__main__":
    main()

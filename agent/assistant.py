"""The agent loop: answer questions about the donor data with Claude, and propose new donors (M2).

For each question, Claude receives the instructions below and the mart schema from the
catalog (agent/schema.py). When Claude asks to run a query, the loop runs it through
agent/query_tool.py, which validates it and runs it as agent_reader, and sends the result
back. Rejections and database errors are sent back too, so Claude can correct its SQL.
The loop stops when Claude answers, or after MAX_TOOL_CALLS tool calls. Every event is
written to the audit log (agent/audit_log.py).

When Claude calls search_documents, the loop searches the project documents through
agent/search_tool.py and sends back the passages with their citations.

When Claude calls get_donor_scores or rank_donors, the loop asks the scoring API (api/main.py)
over HTTP through agent/scoring_tool.py, so this process never loads a model library.

When Claude calls propose_new_donor, the loop checks the donor through
agent/donor_entry.py, which changes nothing. A valid proposal is kept as pending, and
only the application can add it, by calling decide() after the user confirms (agent/ask.py).
Claude has no tool that writes. The outcome of each decision is passed to Claude at the
start of the next question, so that follow-up questions can refer to the new donor.

The model is read from ANTHROPIC_MODEL in .env, and defaults to claude-sonnet-5-5. The
Anthropic library reads the API key from ANTHROPIC_API_KEY.
"""

import json
import os
from dataclasses import dataclass, field

import anthropic

from agent.audit_log import AuditLog
from agent.db import connect
from agent.donor_entry import (PROPOSE_DONOR_TOOL, DonorNotAdded, DonorProposal, add_donor,
                               preview_donor)
from agent.query_tool import QUERY_TOOL, QueryFailed, QueryRejected, QueryResult, run_query
from agent.schema import format_for_prompt, load_mart_schema
from agent.scoring_tool import RANK_TOOL, SCORES_TOOL, TOOL_NAMES, ScoringClient, ScoringUnavailable
from agent.search_tool import SEARCH_TOOL, DocumentSearch, SearchFailed, SearchRecord

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 2048
MAX_TOOL_CALLS = 8

INSTRUCTIONS = """You are a data assistant for a fundraising team. You answer questions about \
donor data by querying a SQL Server database with the run_sql_query tool, you answer questions \
about the project's documentation and the data dictionary with the search_documents tool, you \
give donors' propensity scores with the get_donor_scores and rank_donors tools, and you can \
propose new donors with the propose_new_donor tool.

The data comes from the KDD Cup 1998 dataset: donor records of a national veterans \
organization and the response to one mailing in 1997, called 97NK. It does not describe \
current donors. Donors added through this application have sample = 'entered' and are \
fictional.

Rules:
- Base every figure about the donor data on the result of a query you ran. Never estimate or \
invent figures. If the data cannot answer the question, say so.
- Use search_documents for the meaning of a field or a code, the project's decisions, data \
quality findings, how the models were built and evaluated, and the project's limitations. \
Answer only from the passages it returns, and cite each passage you use by its citation, \
for example (docs/decisions.md > D6: Python driver for SQL Server (M2)). If the passages do \
not answer the question, say so rather than answering from general knowledge.
- Write T-SQL for SQL Server: use TOP (n), not LIMIT, and always name views with their \
schema, for example mart.donor_profile.
- Prefer aggregates, such as counts, sums, and averages, over lists of individual donors.
- If a result is marked as truncated, do not draw conclusions from the partial rows: \
aggregate or filter the query instead.
- If a query is rejected or fails, read the message, correct the SQL, and try again.
- Use get_donor_scores and rank_donors for a donor's likelihood of responding, or for the \
donors most likely to respond. A score is the model's predicted probability of responding to \
the 97NK mailing. Name the model and its version once in your answer. Say that scores of \
learning-sample donors are in-sample, because the model was trained on them; prefer the \
validation sample for rankings unless the user asks otherwise. If the scoring API is not \
running, say so and give the command in the error.
- Use propose_new_donor only when the user asks to add a donor. State and gender are \
required; ZIP code, birth year and month, age, home ownership, and income are optional. \
Use only values the user gave, converted to the codes the tool describes, such as OR for \
Oregon; never invent or guess a value. If state or gender is missing, ask for it instead \
of proposing.
- Propose one donor per request. The tool never adds the donor: the application shows the \
proposal to the user, who confirms or cancels it. Never say that a donor was added unless \
an application note tells you so.
- If the check reports problems, explain them and ask for corrected values. If it reports \
possible duplicates, say so and give their keys.
- You cannot change or delete data. If you are asked to, explain that you cannot.
- Keep answers short: give the main figure first, then any assumption you made, such as \
which sample (learning or validation) you counted.
"""


@dataclass
class QueryRecord:
    sql: str
    status: str  # ok, rejected, failed, or limit
    result: QueryResult | None = None  # kept in memory for the caller; never logged
    error: str = ""


@dataclass
class Answer:
    question: str
    text: str
    queries: list[QueryRecord] = field(default_factory=list)
    proposals: list[DonorProposal] = field(default_factory=list)  # every check, valid or not
    searches: list[SearchRecord] = field(default_factory=list)
    scorings: list[dict] = field(default_factory=list)  # each scoring call: tool, request, count, versions, error
    pending: DonorProposal | None = None  # the valid proposal awaiting the user's decision


class Assistant:
    def __init__(self, client=None, log: AuditLog | None = None, model: str | None = None):
        self.client = client or anthropic.Anthropic()
        self.log = log or AuditLog()
        self.model = model or os.environ.get("ANTHROPIC_MODEL", DEFAULT_MODEL)
        connection = connect()
        try:
            schema_text = format_for_prompt(load_mart_schema(connection))
        finally:
            connection.close()
        # The instructions and schema are the same for every call, so they are marked
        # for prompt caching, which lowers the cost of repeated calls.
        self.system = [{
            "type": "text",
            "text": INSTRUCTIONS + "\n" + schema_text,
            "cache_control": {"type": "ephemeral"},
        }]
        self.tools = [QUERY_TOOL, SEARCH_TOOL, SCORES_TOOL, RANK_TOOL, PROPOSE_DONOR_TOOL]
        self.documents = DocumentSearch()
        self.scoring = ScoringClient()
        self.messages: list[dict] = []  # the conversation, kept for follow-up questions
        self.question_number = 0
        self.pending: DonorProposal | None = None  # set only by ask(), cleared by decide()
        self.notes: list[str] = []  # application notes for Claude, sent with the next question

    def ask(self, question: str) -> Answer:
        """Answer one question, running the queries Claude requests."""
        if self.pending is not None:
            # The application asked a new question without a decision on the proposal.
            self.log.write("donor_decision", self.question_number, decision="discarded",
                           confirm_duplicates=False)
            self.pending = None
            self.notes.append("[Application note: the proposed donor was discarded without "
                              "a decision; nothing was added.]")
        self.question_number += 1
        number = self.question_number
        start = len(self.messages)
        self.log.write("question", number, text=question)
        if self.notes:
            content = [{"type": "text", "text": note} for note in self.notes]
            content.append({"type": "text", "text": question})
        else:
            content = question
        self.messages.append({"role": "user", "content": content})
        answer = Answer(question=question, text="")
        tool_calls = 0
        try:
            while True:
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=MAX_TOKENS,
                    system=self.system,
                    tools=self.tools,
                    messages=self.messages,
                )
                usage = response.usage
                self.log.write(
                    "model_call", number,
                    model=response.model,
                    stop_reason=response.stop_reason,
                    input_tokens=usage.input_tokens,
                    output_tokens=usage.output_tokens,
                    cache_creation_input_tokens=usage.cache_creation_input_tokens,
                    cache_read_input_tokens=usage.cache_read_input_tokens,
                )
                self.messages.append({"role": "assistant", "content": response.content})
                if response.stop_reason != "tool_use":
                    break
                if tool_calls >= MAX_TOOL_CALLS + 2:
                    # Claude kept calling tools after being told the limit was reached.
                    del self.messages[start:]
                    answer.text = (f"Stopped: more than {MAX_TOOL_CALLS} tool calls were needed. "
                                   "Try asking a narrower question.")
                    self.log.write("answer", number, text=answer.text, stopped=True)
                    return answer
                tool_results = []
                for block in response.content:
                    if block.type != "tool_use":
                        continue
                    tool_calls += 1
                    if block.name == PROPOSE_DONOR_TOOL["name"]:
                        tool_results.append(self._run_proposal(block, tool_calls, number, answer))
                    elif block.name == SEARCH_TOOL["name"]:
                        tool_results.append(self._run_search(block, tool_calls, number, answer))
                    elif block.name in TOOL_NAMES:
                        tool_results.append(self._run_scoring(block, tool_calls, number, answer))
                    else:
                        record = self._run_tool(block, tool_calls, number)
                        answer.queries.append(record)
                        tool_results.append(self._tool_result_message(block.id, record))
                self.messages.append({"role": "user", "content": tool_results})
        except Exception as error:
            # Keep the conversation valid for the next question, and record the failure.
            del self.messages[start:]
            self.log.write("error", number, error_type=type(error).__name__, message=str(error))
            raise

        answer.text = "".join(block.text for block in response.content if block.type == "text")
        if response.stop_reason == "max_tokens":
            answer.text += "\n[The answer was cut off at the output limit.]"
        self.notes = []  # delivered with this question
        self.pending = answer.pending
        self.log.write("answer", number, text=answer.text, query_count=len(answer.queries),
                       search_count=len(answer.searches), scoring_count=len(answer.scorings),
                       proposal_pending=self.pending is not None)
        return answer

    def _run_scoring(self, block, call_number: int, number: int, answer: Answer) -> dict:
        """Get scores from the scoring API. Logs the request, the count, and the model version."""
        arguments = block.input if isinstance(block.input, dict) else {}
        self.log.write("tool_call", number, tool=block.name, call_number=call_number, arguments=arguments)
        entry = {"tool": block.name, "request": arguments, "count": 0, "versions": [], "error": ""}
        if call_number > MAX_TOOL_CALLS:
            entry["error"] = (f"The limit of {MAX_TOOL_CALLS} tool calls per question is reached. "
                              "Answer with the results you have.")
        else:
            try:
                reply, versions = self.scoring.run(block.name, arguments)
                entry["count"], entry["versions"] = len(reply["scores"]), versions
            except (ScoringUnavailable, ValueError) as failure:
                entry["error"] = str(failure)
        answer.scorings.append(entry)
        if entry["error"]:
            self.log.write("tool_result", number, call_number=call_number, status="failed", error=entry["error"])
            return {"type": "tool_result", "tool_use_id": block.id,
                    "content": json.dumps({"status": "failed", "error": entry["error"]}), "is_error": True}
        self.log.write("tool_result", number, call_number=call_number, status="ok",
                       score_count=entry["count"], model_versions=entry["versions"])
        return {"type": "tool_result", "tool_use_id": block.id, "content": json.dumps(reply), "is_error": False}

    def _run_search(self, block, call_number: int, number: int, answer: Answer) -> dict:
        """Search the documents. Logs the query and the citations returned, not their text."""
        query = str(block.input.get("query", "")) if isinstance(block.input, dict) else ""
        self.log.write("tool_call", number, tool=block.name, call_number=call_number, query=query)
        error = ""
        if call_number > MAX_TOOL_CALLS:
            error = (f"The limit of {MAX_TOOL_CALLS} tool calls per question is reached. "
                     "Answer with the results you have.")
        elif not query.strip():
            error = "The query is empty."
        if not error:
            try:
                record, results = self.documents.search(query)
            except SearchFailed as failure:
                error = str(failure)
        if error:
            answer.searches.append(SearchRecord(query=query, error=error))
            self.log.write("tool_result", number, call_number=call_number, status="failed", error=error)
            return {"type": "tool_result", "tool_use_id": block.id,
                    "content": json.dumps({"status": "failed", "error": error}), "is_error": True}
        answer.searches.append(record)
        self.log.write("tool_result", number, call_number=call_number, status="ok",
                       citations=record.citations, stale_documents=record.stale)
        return {"type": "tool_result", "tool_use_id": block.id,
                "content": json.dumps(record.to_model_dict(results), ensure_ascii=False), "is_error": False}

    def decide(self, add: bool, confirm_duplicates: bool = False) -> int | None:
        """Record the user's decision on the pending proposal, and add the donor if confirmed.

        Only the application calls this, after asking the user. Returns the new key, or None
        when the user cancels. Raises DonorNotAdded if the donor could not be added, for
        example when a possible duplicate appeared after the check and was not confirmed.
        """
        proposal = self.pending
        if proposal is None:
            raise RuntimeError("There is no proposed donor to decide on.")
        self.pending = None
        number = self.question_number
        self.log.write("donor_decision", number, decision="add" if add else "cancel",
                       confirm_duplicates=confirm_duplicates)
        if not add:
            self.notes.append("[Application note: the user cancelled the proposed donor; "
                              "nothing was added.]")
            return None
        try:
            key = add_donor(proposal, confirm_duplicates)
        except Exception as error:
            self.log.write("donor_add_failed", number, error_type=type(error).__name__,
                           error_number=getattr(error, "number", None), message=str(error))
            self.notes.append("[Application note: the user confirmed the proposed donor, but it "
                              f"was not added: {error}]")
            raise
        self.log.write("donor_added", number, controln=key, values=proposal.values)
        self.notes.append("[Application note: the user confirmed the proposed donor, and it was "
                          f"added with key {key}.]")
        return key

    def _run_proposal(self, block, call_number: int, number: int, answer: Answer) -> dict:
        """Check a proposed donor; nothing is written. Returns the tool result message."""
        arguments = block.input if isinstance(block.input, dict) else {}
        self.log.write("tool_call", number, tool=block.name, call_number=call_number,
                       arguments=arguments)
        error = ""
        if call_number > MAX_TOOL_CALLS:
            error = (f"The limit of {MAX_TOOL_CALLS} tool calls per question is reached. "
                     "Answer with the results you have.")
        elif answer.pending is not None:
            error = ("Only one donor can be proposed per request. The earlier proposal is "
                     "awaiting the user's decision.")
        if error:
            self.log.write("tool_result", number, call_number=call_number, status="refused",
                           error=error)
            return {"type": "tool_result", "tool_use_id": block.id,
                    "content": json.dumps({"status": "refused", "error": error}), "is_error": True}
        try:
            proposal = preview_donor(arguments)
        except DonorNotAdded as failure:
            self.log.write("tool_result", number, call_number=call_number, status="failed",
                           error=str(failure))
            return {"type": "tool_result", "tool_use_id": block.id,
                    "content": json.dumps({"status": "failed", "error": str(failure)}),
                    "is_error": True}
        answer.proposals.append(proposal)
        if proposal.is_valid:
            answer.pending = proposal
        self.log.write("donor_proposal", number, call_number=call_number, **proposal.to_log_dict())
        return {
            "type": "tool_result",
            "tool_use_id": block.id,
            "content": json.dumps(proposal.to_model_dict(), ensure_ascii=False, default=str),
            "is_error": False,
        }

    def _run_tool(self, block, call_number: int, number: int) -> QueryRecord:
        sql = block.input.get("sql", "") if isinstance(block.input, dict) else ""
        self.log.write("tool_call", number, tool=block.name, call_number=call_number, sql=sql)
        if block.name != QUERY_TOOL["name"]:
            record = QueryRecord(sql=sql, status="failed", error=f"Unknown tool {block.name}.")
        elif call_number > MAX_TOOL_CALLS:
            record = QueryRecord(sql=sql, status="limit", error=(
                f"The limit of {MAX_TOOL_CALLS} tool calls per question is reached. "
                "Answer with the results you have."))
        else:
            try:
                record = QueryRecord(sql=sql, status="ok", result=run_query(sql))
            except QueryRejected as error:
                record = QueryRecord(sql=sql, status="rejected", error=str(error))
            except QueryFailed as error:
                record = QueryRecord(sql=sql, status="failed", error=str(error))
        result = record.result
        self.log.write(
            "tool_result", number,
            call_number=call_number,
            status=record.status,
            row_count=len(result.rows) if result else None,
            truncated=result.truncated if result else None,
            elapsed_seconds=result.elapsed_seconds if result else None,
            error=record.error or None,
        )
        return record

    @staticmethod
    def _tool_result_message(tool_use_id: str, record: QueryRecord) -> dict:
        if record.result is not None:
            content = record.result.to_model_dict()
        else:
            content = {"status": record.status, "error": record.error}
        return {
            "type": "tool_result",
            "tool_use_id": tool_use_id,
            "content": json.dumps(content, ensure_ascii=False, default=str),
            "is_error": record.result is None,
        }

"""The agent loop: answer questions about the donor data with Claude (M2).

For each question, Claude receives the instructions below and the mart schema from the
catalog (agent/schema.py). When Claude asks to run a query, the loop runs it through
agent/query_tool.py, which validates it and runs it as agent_reader, and sends the result
back. Rejections and database errors are sent back too, so Claude can correct its SQL.
The loop stops when Claude answers, or after MAX_TOOL_CALLS queries. Every event is
written to the audit log (agent/audit_log.py).

The model is read from ANTHROPIC_MODEL in .env, and defaults to claude-sonnet-5-5. The
Anthropic library reads the API key from ANTHROPIC_API_KEY.
"""

import json
import os
from dataclasses import dataclass, field

import anthropic

from agent.audit_log import AuditLog
from agent.db import connect
from agent.query_tool import QUERY_TOOL, QueryFailed, QueryRejected, QueryResult, run_query
from agent.schema import format_for_prompt, load_mart_schema

DEFAULT_MODEL = "claude-sonnet-5-5"
MAX_TOKENS = 2048
MAX_TOOL_CALLS = 8

INSTRUCTIONS = """You are a data assistant for a fundraising team. You answer questions about \
donor data by querying a SQL Server database with the run_sql_query tool.

The data comes from the KDD Cup 1998 dataset: donor records of a national veterans \
organization and the response to one mailing in 1997, called 97NK. It does not describe \
current donors.

Rules:
- Base every number in your answer on the result of a query you ran. Never estimate or \
invent figures. If the data cannot answer the question, say so.
- Write T-SQL for SQL Server: use TOP (n), not LIMIT, and always name views with their \
schema, for example mart.donor_profile.
- Prefer aggregates, such as counts, sums, and averages, over lists of individual donors.
- If a result is marked as truncated, do not draw conclusions from the partial rows: \
aggregate or filter the query instead.
- If a query is rejected or fails, read the message, correct the SQL, and try again.
- You can only read data. If you are asked to change, add, or delete data, explain that \
you cannot.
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
        self.messages: list[dict] = []  # the conversation, kept for follow-up questions
        self.question_number = 0

    def ask(self, question: str) -> Answer:
        """Answer one question, running the queries Claude requests."""
        self.question_number += 1
        number = self.question_number
        start = len(self.messages)
        self.log.write("question", number, text=question)
        self.messages.append({"role": "user", "content": question})
        answer = Answer(question=question, text="")
        tool_calls = 0
        try:
            while True:
                response = self.client.messages.create(
                    model=self.model,
                    max_tokens=MAX_TOKENS,
                    system=self.system,
                    tools=[QUERY_TOOL],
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
                    answer.text = (f"Stopped: more than {MAX_TOOL_CALLS} queries were needed. "
                                   "Try asking a narrower question.")
                    self.log.write("answer", number, text=answer.text, stopped=True)
                    return answer
                tool_results = []
                for block in response.content:
                    if block.type != "tool_use":
                        continue
                    tool_calls += 1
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
        self.log.write("answer", number, text=answer.text, query_count=len(answer.queries))
        return answer

    def _run_tool(self, block, call_number: int, number: int) -> QueryRecord:
        sql = block.input.get("sql", "") if isinstance(block.input, dict) else ""
        self.log.write("tool_call", number, tool=block.name, call_number=call_number, sql=sql)
        if block.name != QUERY_TOOL["name"]:
            record = QueryRecord(sql=sql, status="failed", error=f"Unknown tool {block.name}.")
        elif call_number > MAX_TOOL_CALLS:
            record = QueryRecord(sql=sql, status="limit", error=(
                f"The limit of {MAX_TOOL_CALLS} queries per question is reached. "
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

"""The agent's audit log: one JSON line per event (M2).

Every question, model call, tool call, tool result, and answer is written to
logs/agent.jsonl, which is ignored by git, and so is every proposed donor
(donor_proposal), the user's decision on it (donor_decision), and its outcome
(donor_added or donor_add_failed). Each line carries a UTC timestamp, the
session ID of the run, and the number of the question within the session, so that all
the events of one question can be grouped. The file is opened, appended to, and closed
for each event, so nothing is lost if a run stops. Query result rows are never logged,
only their count, and neither the API key nor a database password is ever logged. The
values of proposed and added donors are logged, so that the log shows what was written;
every donor added through the agent is fictional.
"""

import json
import uuid
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_LOG_PATH = Path("logs/agent.jsonl")


class AuditLog:
    def __init__(self, path: Path | str = DEFAULT_LOG_PATH) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.session_id = uuid.uuid4().hex

    def write(self, event: str, question_number: int, **fields) -> None:
        """Append one event to the log."""
        record = {
            "time": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "session_id": self.session_id,
            "question_number": question_number,
            "event": event,
            **fields,
        }
        with self.path.open("a", encoding="utf-8") as log_file:
            log_file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

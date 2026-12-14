# Donor Intelligence Platform

[![CI](https://github.com/karanbayns/donor-intelligence-platform/actions/workflows/ci.yml/badge.svg)](https://github.com/karanbayns/donor-intelligence-platform/actions/workflows/ci.yml)

An end-to-end applied AI project built on public fundraising data. It combines an SQL Server data mart, a donor propensity model, and an evaluated retrieval-augmented generation (RAG) agent.

## Problem statement

Fundraising teams keep donor and gift records in relational databases, but deciding which donors to contact and answering questions about the data normally requires an analyst to write SQL and build one-off models. Outreach budgets are limited, so contacting donors who are unlikely to give, can be a waste of resources.

This project builds an end-to-end system on public data: a SQL Server data mart, a model that ranks donors by their likelihood to give, and an AI agent that answers questions using the database, the model, and the project documentation. The agent is evaluated on a fixed set of test questions, so its accuracy is evaluated rather than assumed.

**Intended users.** Fundraising and outreach staff who need ranked lists and clear answers without writing SQL queries, and analysts who maintain the data and review the results.

**Success criteria.**
- The model outperforms a simple baseline on held-out test data.
- The agent is scored on SQL correctness, retrieval quality, tool selection, and faithfulness.
- Limitations are documented.

**Out of scope.** Real donor data, production deployment, and any use of the model for decisions about real individuals.

## Architecture

![Architecture diagram](docs/architecture.svg)

The system is designed around five components.

- **Data layer.** Public files are loaded into SQL Server and organized into staging, core, and mart schemas using T-SQL. One command rebuilds every layer and checks the result.
- **AI agent.** An agent built on the Anthropic Claude API answers questions in plain language by writing SQL queries against the mart views. It connects through a read-only login, so its queries cannot change data. It can also add a new donor: it fills in typed fields, a person confirms a preview, and a stored procedure inserts the record. It answers questions about the project documentation and the data dictionary by searching them, and cites the file and section of each passage it uses. It also gives donors' propensity scores, by calling the scoring API.
- **Propensity model.** Models trained on features from the mart rank donors by likelihood to respond: logistic regression as the baseline, compared with LightGBM, XGBoost, and a deep neural network, each tuned with Optuna. The model with the highest cross-validated ROC AUC is served through a scoring API (`docs/decisions.md`, D13 and D14).
- **Evaluation.** The models are evaluated once on held-out test data against a baseline, and the agent on a fixed set of test questions; the results are reported in this README.
- **Interface.** A Streamlit application with four pages: Ask, Rankings, Donor lookup, and Model results (`docs/decisions.md`, D15).

## Data

The project uses the KDD Cup 1998 dataset from the UCI Machine Learning Repository. It contains donor records from a national veterans organization, with response targets drawn from a single mailing. The learning file has 95,412 records and 481 fields, and the validation file has 96,367 records and 479 fields. Targets for the validation records are supplied in a separate file.

Citation: Parsa, I. (1998). KDD Cup 1998 [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5401H

The raw data is not stored in this repository. `scripts/download_data.py` downloads it, and `DATA.md` records the source, citation, and usage terms. The dataset terms require users to notify the providers when they produce results from the data.

## Database

The database is SQL Server 2022 Developer edition, running in Docker. One command downloads the data, builds every layer, and checks the result.

### Prerequisites
- Docker with Docker Compose v2 (the `docker compose` command). The project was tested with Docker Desktop on an Apple silicon Mac, with Rosetta emulation for x86_64/amd64 images turned on in Docker Desktop's settings, because the SQL Server image is built only for amd64.
- uv, which runs the data download script.
- Port 1433 free on the host, because the container publishes SQL Server on that port.
- Network access on the first run, to download the SQL Server image and the KDD Cup 1998 data from the UCI KDD archive.

### Setup
1. Copy `.env.example` to `.env`.
2. Set `MSSQL_SA_PASSWORD`, the SQL Server administrator password. It must have at least 8 characters and include three of these four kinds: uppercase letters, lowercase letters, digits, and symbols.
3. Set `AGENT_DB_PASSWORD`, the password for the read-only agent login. It must have at least 16 characters.
4. Set `AGENT_WRITER_PASSWORD`, the password for the login that adds donors. It must have at least 16 characters.

In all three passwords, use only letters, digits, and `! @ # % ^ * _ + = . -`. The scripts pass the passwords through the shell and into SQL, where other characters can break a command. `scripts/create_agent_login.sh` and `scripts/create_donor_entry.sh` enforce these rules for `AGENT_DB_PASSWORD` and `AGENT_WRITER_PASSWORD`; `MSSQL_SA_PASSWORD` is not checked. `.env` is listed in `.gitignore`, so it is never committed.

### Rebuild the database
From the repository root, run:

```bash
./scripts/rebuild_database.sh
```

The script runs 11 steps in order. It checks the prerequisites, downloads the raw data if it is missing, starts the container and waits until it is healthy, loads the staging tables, creates and loads the core tables, creates the index, creates and checks the mart views, creates and tests the read-only agent login, creates and tests the donor entry procedures and their login, and runs the SQL assertions. It stops at the first error and names the step that failed.

On an Apple silicon Mac with the SQL Server image already downloaded, a full run from a clean clone took 85 seconds, including the data download. On a new machine, the first run also downloads the SQL Server image, which takes longer, depending on the connection.

### Running it again
The script is safe to run again on an existing database. Raw files that are already present are not downloaded again. The staging and core tables are rebuilt from the raw files, so any change made to those tables since the last run is replaced. Donors added through the agent are removed, but the sequence that numbers them is kept, so their keys are not reused.

### Run a query
With the database running, run a query inside the container with `sqlcmd`, the command-line client that the project's scripts use.

As the read-only agent login, which reads the mart views only:

```bash
set -a; source .env; set +a
docker compose exec -T -e AGENT_DB_PASSWORD="$AGENT_DB_PASSWORD" sqlserver bash -c \
  '/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U agent_reader -P "$AGENT_DB_PASSWORD" -d donor_intelligence -b -I -W -Q "SELECT sample, COUNT(*) AS donors FROM mart.donor_profile GROUP BY sample;"'
```

The first line reads the passwords from `.env` into the shell, as `scripts/rebuild_database.sh` does, and is needed once per terminal. `agent_reader` cannot change data and cannot read the `stg` and `core` schemas (`docs/decisions.md`, D5), so this is the safer way to look at the data.

As the administrator, which is the only way to read the `stg` and `core` schemas:

```bash
docker compose exec -T sqlserver bash -c \
  '/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -d donor_intelligence -b -I -W -Q "SELECT COUNT(*) AS donors FROM core.donor;"'
```

`MSSQL_SA_PASSWORD` is already set inside the container, so it is not passed in. This login can change and delete data, so use `SELECT` statements only.

To run a file of statements instead of a single query, copy it into the container and use `-i`:

```bash
docker compose cp my_query.sql sqlserver:/tmp/my_query.sql
docker compose exec -T sqlserver bash -c \
  '/opt/mssql-tools18/bin/sqlcmd -C -S localhost -U sa -P "$MSSQL_SA_PASSWORD" -d donor_intelligence -b -I -W -i /tmp/my_query.sql'
```

The single quotes around the `sqlcmd` command are required: they let the container expand the password variable, so no password appears in the command line or in the shell history. The other options are `-C`, which trusts the container's self-signed certificate, `-b`, which stops at the first error, `-I`, which enables quoted identifiers, `-d`, which selects the database, and `-W`, which removes trailing spaces from the output.

To ask a question in plain language instead of writing SQL, use the [agent](#agent), which writes the query, runs it as `agent_reader`, and shows the SQL it used.

### Notes
- The container is named `donor-sqlserver`, so only one copy of the project can run at a time. To stop it and keep the data, run `docker compose down`. Adding `-v` also deletes the data volume.
- SQL Server Developer edition is licensed for development and testing, not for production. Running the container accepts the SQL Server licence terms (`ACCEPT_EULA: "Y"` in `compose.yaml`).

## Agent

The agent is a command-line application that answers questions about the donor data and the project documentation, gives donors' propensity scores, and adds new donors. It uses the Anthropic Claude API; the model is set by `ANTHROPIC_MODEL` in `.env`, and defaults to `claude-sonnet-5-5`.

### Setup
1. Rebuild the database as described in [Database](#database).
2. Set `ANTHROPIC_API_KEY` in `.env` to a key from the Claude Console. API use is billed separately from a Claude subscription.
3. Build the document search index with `uv run python -m retrieval.index`. The first run downloads the embedding model (about 67 MB) into `retrieval/cache/`. Run it again whenever a document changes; the agent notes when the index is out of date.

uv installs the Python dependencies on the first run. Run every command from the repository root.

### Usage
```bash
uv run --env-file .env python -m agent.ask "How many donors responded to the 97NK mailing?"
uv run --env-file .env python -m agent.ask
```

The first command answers one question. The second starts a session in which follow-up questions keep the earlier conversation; press Return on an empty line to end it. Each answer is followed by the SQL statements that produced it, by the documents it searched, with the citations returned, and by any scores it requested.

### How it works
- **Schema.** Claude receives every mart view and column with its description, read from the database (`docs/mart_columns.csv`).
- **Queries.** The query tool accepts one SELECT statement that reads only mart views, checked with sqlglot before it is sent. It runs the statement as `agent_reader`, returns at most 100 rows, and cancels it after 30 seconds. Rejections and database errors are sent back to Claude, which can correct the query. Each question allows at most 8 tool calls.
- **Documents.** The search tool looks through README.md, DATA.md, the files in `docs/`, the data dictionary, and `valtargt.readme`. It combines embeddings from a local open model (BAAI/bge-small-en-v1.5, run with fastembed) with BM25 keyword ranking, and returns five passages, each cited by file and section (`docs/decisions.md`, D12). The index is built locally and is not committed, because the data dictionary is distributed with the dataset under the usage terms in `DATA.md`.
- **Scores.** Two tools give propensity scores: `get_donor_scores` for up to 20 donors, and `rank_donors` for the 50 or fewer donors of one sample with the highest scores. They call the [scoring API](#scoring-api) over HTTP, so the agent's own process never loads a model library (`docs/decisions.md`, D10 and D14). Scores of learning-sample donors are flagged as in-sample. If the API is not running, the tools say so and give the command to start it, and the other tools keep working.
- **Adding donors.** Claude can propose a donor, which the database validates without changing data. The application shows the proposal, and the donor is added only if you type `yes`; a possible duplicate needs a second `yes`. Claude has no tool that writes: only the application adds the donor, through a stored procedure run as `agent_writer` (`docs/decisions.md`, D7). In the [application](#application), Add donor and Cancel buttons replace typing `yes`.
- **Log.** Every question, SQL statement, search query and its citations, scoring call and the model version that answered it, tool result, proposal, decision, and new key is written to `logs/agent.jsonl`, which is not committed. Query result rows and passage texts are never logged.

### Document retrieval

The agent answers questions about the project's documentation with retrieval-augmented generation: it searches the documents, and answers only from the passages the search returns, citing each one (`docs/decisions.md`, D12).

```mermaid
flowchart TB
    subgraph build["Build the index: uv run python -m retrieval.index"]
        direction LR
        docs["README.md, DATA.md, docs/*.md"] --> chunk["Chunk: Markdown by heading,<br>data dictionary by field"]
        data["cup98dic.txt, valtargt.readme"] --> chunk
        chunk --> embed["Embed each chunk<br>bge-small-en-v1.5, run locally"]
        embed --> index[("retrieval/index/")]
    end
    question["Question"] --> tool["Claude calls search_documents"]
    tool --> dense["Cosine similarity<br>on embeddings"]
    tool --> sparse["BM25 keyword ranking"]
    index --> dense
    index --> sparse
    dense -->|"top 50"| fuse["Reciprocal rank fusion<br>1 / (60 + rank)"]
    sparse -->|"top 50"| fuse
    fuse --> passages["5 passages, each cited as<br>file and section"]
    passages --> answer["Claude answers from the passages<br>and cites each one"]
```

The index is built before the agent is first used, and again whenever a document changes. The two rankings are complementary: embeddings match meaning, and BM25 matches exact field names and codes, such as `RFA_2`, which an embedding can miss.

### Checks

Each check below can be run on its own. Two of them add test donors, which the next rebuild removes ([Running it again](#running-it-again)).

| Command (`uv run --env-file .env python -m ...`) | Checks | API calls |
|---|---|---|
| `agent.check_connection` | The connection as `agent_reader` | None |
| `agent.check_schema` | Every mart view and column has a description that `agent_reader` can read | None |
| `agent.check_query_tool` | Validation, permissions, the row limit, and the timeout | None |
| `agent.check_donor_tool` | The donor rules, duplicates, and the `agent_writer` procedures; adds 2 test donors | None |
| `agent.check_assistant` | One question with a known answer, and its log | A few |
| `agent.check_donor_entry` | Proposal, cancellation, confirmation, and the log; adds 1 test donor | About 6 to 8 |
| `retrieval.check_retrieval` (no `--env-file` needed) | Document search on 12 questions with known sources; writes `docs/retrieval_eval.md`. With `--fail-below 1.0`, as in continuous integration, it fails if a question is not answered in the first five results | None |

## Scoring API

The scoring API serves the propensity model chosen by the selection rule: the highest mean cross-validated ROC AUC, fixed before the test set was scored (`docs/decisions.md`, D13). It is a FastAPI application that listens on `127.0.0.1` only, so it is reachable from this computer alone.

### Start
1. Rebuild the database as described in [Database](#database), and keep it running.
2. The trained models are committed (`docs/decisions.md`, D19), so no training is normally needed. If `models/` holds no `propensity_*.joblib` files, train them with `uv run --env-file .env python -m model.train --model all`, which takes a few hours. The results are in `docs/model_cv.md`.
3. From the repository root, run:

```bash
uv run --env-file .env uvicorn api.main:app --host 127.0.0.1 --port 8000
```

At startup, the API loads the selected model, checks that its version matches `models/selected_model.json`, reads the features of every donor from the mart views, and scores them in memory; this takes some seconds. It refuses to start if the model file was replaced after the selection. Interactive documentation is at http://127.0.0.1:8000/docs.

### Endpoints

| Endpoint | Returns |
|---|---|
| `GET /health` | The model and its version, the selection rule, the number of donors scored in each sample, and the mailing cut-off |
| `GET /donors/{controln}/score` | One donor's score |
| `GET /rankings?sample=validation&top=100` | The donors of one sample with the highest scores, best first (`top` from 1 to 1,000) |

Each score gives the predicted probability of responding to the 97NK mailing, the decile within the donor's sample (1 holds the 10% with the highest scores), whether the mailing rule of D11 would mail the donor, the sample, whether the donor was in the training data, and the model and its version. Learning-sample donors were used for training, so their scores are in-sample; validation-sample scores are not. An unknown key returns 404. A donor entered through the agent returns 422 with the reason: the model needs a gift history and a 97NK mailing, and entered donors have neither.

### Check
```bash
uv run --env-file .env python -m api.check_api
```

The check starts the application in its own process, without a server, and tests every endpoint, the error responses, and, once the test evaluation has run (`model/evaluate.py`), that the API's scores for validation donors equal the recorded test predictions.

## Application

A Streamlit application gives access to the agent, the rankings, and the model results without the command line (`docs/decisions.md`, D15). It listens on `127.0.0.1` only, as set in `.streamlit/config.toml`, because it can add donors and has no login.

### Start
1. Rebuild the database and set up the agent as described in [Database](#database) and [Agent](#agent).
2. Start the scoring API in one terminal, as described in [Scoring API](#scoring-api).
3. In a second terminal, from the repository root, run:

```bash
uv run --env-file .env streamlit run app/app.py
```

The application opens at http://127.0.0.1:8501. It also starts without the scoring API: the Ask and Model results pages work, and the Rankings and Donor lookup pages say that the API is not running and give the command to start it. The sidebar shows whether the database and the scoring API are reachable.

### Pages

| Page | Shows |
|---|---|
| Ask | A conversation with the agent. Each answer can be expanded to show the SQL it ran, the documents it searched with their citations, and the scores it requested. Each passage found by a document search has a thumbs up and a thumbs down, to rate whether it is relevant to the search (`docs/decisions.md`, D17). A proposed donor is shown with Add donor and Cancel buttons. A possible duplicate must first be confirmed with a checkbox, and the question box stays disabled until the proposal is decided. |
| Rankings | The donors of one sample with the highest scores, up to 1,000, with each donor's decile and whether the mailing rule of D11 would mail the donor, and a CSV download |
| Donor lookup | One donor's score and main attributes, read from `mart.donor_profile` as `agent_reader` |
| Model results | The selected model, the cross-validation and test-set reports with their charts, and the model card |

Each browser session has its own conversation, which is written to `logs/agent.jsonl`, as on the command line.

Passage ratings are saved to `logs/retrieval_feedback.csv`, which is not committed, for an offline calculation of precision@k. Each rating, change, or removal adds one row, with the session ID and question number used in `logs/agent.jsonl`, the search query, the passage's rank and citation, and the rating: 1 for relevant, 0 for not relevant, and empty when the rating was removed. For each passage, the latest row counts. Passage texts and answers are not saved.

### Check
```bash
uv run --env-file .env python app/check_app.py
```

The check uses Streamlit's AppTest, without a browser. It runs the whole application once, and then each page on its own, both with the scoring API at its usual address and with no API. It never sends a question to the agent, so it makes no Claude API calls. It also rates a passage on a prepared conversation and checks that exactly one row is written, to a temporary file rather than `logs/retrieval_feedback.csv`.

## Continuous integration

GitHub Actions runs `.github/workflows/ci.yml` on every push to `main` and on every pull request. The workflow needs no secrets, no database, and no Claude API key.

| Job | Checks |
|---|---|
| Lock file and lint | `uv.lock` matches `pyproject.toml`, and `ruff check .` passes with the correctness rules set in `pyproject.toml` (syntax errors, undefined names, and unused imports and variables) |
| Document retrieval | Downloads the two KDD Cup 1998 documentation files from the UCI KDD Archive and checks their SHA-256 hashes, builds the search index, and runs `retrieval.check_retrieval --fail-below 1.0`, which fails if any of the 12 test questions is not answered in the first five results |

The checks that need SQL Server or the Claude API, listed under [Agent](#agent), [Scoring API](#scoring-api), and [Application](#application), are run locally.

## Milestones

| Milestone | Focus |
|---|---|
| M1 | SQL Server data foundation |
| M2 | AI agent: natural-language queries into the mart and adding new donors |
| M3 | Propensity model, scoring API, and document retrieval for the agent |
| M4 | Evaluation of the model and the agent |
| M5 | Interface and packaging: the Streamlit application, continuous integration, and the final write-up |

Detailed issues are tracked on the repository's Milestones page.

## Technology

- SQL Server 2022 in Docker, with T-SQL for the data layer
- Python for data processing, modelling, and the agent
- scikit-learn, LightGBM, XGBoost, and PyTorch for the propensity models, with Optuna for tuning
- Anthropic Claude API as the language model provider
- FastAPI and uvicorn for the scoring API, and httpx for the agent's calls to it
- Streamlit for the interface
- GitHub Actions for continuous integration, with ruff for linting
- fastembed and rank-bm25 for document retrieval, with embeddings stored as NumPy arrays

## Getting started

1. Rebuild the database as described in [Database](#database).
2. Set up and run the agent as described in [Agent](#agent).
3. Train the models and start the scoring API as described in [Scoring API](#scoring-api).
4. Start the application as described in [Application](#application).

## Evaluation results

### Propensity model

The four models were evaluated once on the test set: the KDD Cup 1998 validation sample, 96,367 donors, of whom 4,873 (5.06%) responded to the 97NK mailing. The full results, with the charts and the results by segment, are in `docs/model_evaluation.md` and `docs/model_card.md`.

| Model | ROC AUC (95% interval) | Top-decile lift | Donors mailed | Net profit (95% interval) |
|---|---|---|---|---|
| Logistic regression (baseline) | 0.6305 (0.6218 to 0.6379) | 2.07 | 50,641 | $8,603 ($6,833 to $10,257) |
| LightGBM | 0.6277 (0.6193 to 0.6355) | 2.06 | 57,529 | $9,266 ($7,241 to $11,261) |
| **XGBoost (selected)** | **0.6304 (0.6224 to 0.6377)** | **2.12** | **52,340** | **$8,431 ($6,526 to $10,180)** |
| Deep neural network | 0.6322 (0.6240 to 0.6401) | 2.11 | 50,539 | $7,828 ($6,099 to $9,426) |
| Mailing every donor | | | 96,367 | $10,560 |

- XGBoost was selected before the test set was scored, by the highest cross-validated ROC AUC (0.6285; `docs/decisions.md`, D13).
- The four models perform alike: no model's ROC AUC differs from the baseline's, because every paired interval of the difference includes 0.
- No model's net profit exceeds that of mailing every donor, because the mailing rule uses one average gift for every donor. A two-stage model that also predicts the gift amount is the main recommended improvement.
- The selected model is well calibrated: its predicted response rate is within 0.65 percentage points of the actual rate in every gender, age, and state segment.
- A defect in the first final refit, a 4-tree XGBoost model, was found on the test set and corrected without changing the selection (D16). The first results are kept in `docs/model_evaluation_first_run.md`.

### Agent

The agent was evaluated on 22 questions that use all five of its tools, each asked once in a new session, against the selected model served by the scoring API. The questions are in `eval/m4_questions.json`, and the results in `docs/agent_eval_m4.md`.

| Measure | Result |
|---|---|
| Questions passed | 22 of 22 |
| SQL execution match (10 questions) | 10 of 10 |
| Retrieval hit rate (5 questions) | 5 of 5 |
| Tool selection accuracy (22 questions) | 22 of 22 |
| Faithfulness: answers rated fully supported | 22 of 22 |

Limits of these results:
- Each question was asked once, so the results show no failures on this set, not that the agent never fails.
- The faithfulness ratings were given by the developer of the agent; an independent reviewer would be a stronger test.
- The four document questions reuse questions from the retrieval test set (`eval/retrieval_questions.json`), so they do not test retrieval independently.
- The automatic number check flagged 14 of the 22 answers. The agent keeps only the citations of the passages it reads, not their text, so numbers taken from documents are always flagged. Every flagged answer was reviewed, and all were rated fully supported.

## Limitations and responsible use

- The data comes from a mailing campaign in the late 1990s, so findings do not describe current donors.
- No real donor data is used. The model is a demonstration and is not intended for decisions about real individuals.
- A rebuild replaces all staging and core data, including any donors added through the agent.
- Donors added through the agent must be fictional. Names are not stored, but a birth date, ZIP code, and gender together can identify a real person.
- The model card, with the results by segment and the model's limits, is in `docs/model_card.md`.

## Future work

- **Predict the gift amount.** No model's net profit exceeds that of mailing every donor, because the mailing rule applies one average gift to every donor (`docs/decisions.md`, D11). A two-stage model, predicting first the likelihood of a gift and then its amount, is the main recommended improvement.
- **Score new donors.** The model needs a gift history and a 97NK mailing, so the scoring API declines donors entered through the agent (`docs/decisions.md`, D14). A separate model built on demographic fields could score them. Every donor in this data is a lapsing donor (`docs/decisions.md`, D9), so such a model would describe a lapsing donor with those attributes, which is a limitation to state rather than to hide. Tracked as [issue 22](https://github.com/karanbayns/donor-intelligence-platform/issues/22).

Either would follow the method used here: a selection rule fixed before the test set is scored, one evaluation on held-out donors, and documented limits.

## AI-assisted development

Claude Code, Anthropic's AI coding assistant, was used during the development of this project.

## Licence

This project is released under the terms in the [LICENSE](LICENSE) file.

## Author

Karan Singh Bains

# Donor Intelligence Platform

An end-to-end applied AI project built on public fundraising data. It combines an SQL Server data mart, a donor propensity model, and an evaluated retrieval-augmented generation (RAG) agent.

## Problem statement

Fundraising teams keep donor and gift records in relational databases, but deciding which donors to contact and answering questions about the data normally requires an analyst to write SQL and build one-off models. Outreach budgets are limited, so contacting donors who are unlikely to give wastes resources.

This project builds an end-to-end system on public data: a SQL Server data mart, a model that ranks donors by their likelihood to give, and an AI agent that answers questions using the database, the model, and the project documentation. The agent is evaluated on a fixed set of test questions, so its accuracy is measured rather than assumed.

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
- **AI agent.** An agent built on the Anthropic Claude API answers questions in plain language by writing SQL queries against the mart views. It connects through a read-only login, so its queries cannot change data. It can also add a new donor: it fills in typed fields, a person confirms a preview, and a stored procedure inserts the record. Later milestones add two more tools: the scoring service and retrieval over project documents.
- **Propensity model.** A model trained on features from the mart ranks donors by likelihood to respond and is served through a scoring API. A graph neural network is trained as a challenger and compared with it on the same validation data.
- **Evaluation.** A fixed set of test questions measures the agent, and the results are reported in this README.
- **Interface.** A Streamlit application for fundraising staff.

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

In both passwords, use only letters, digits, and `! @ # % ^ * _ + = . -`. The scripts pass the passwords through the shell and into SQL, where other characters can break a command. `scripts/create_agent_login.sh` enforces these rules for `AGENT_DB_PASSWORD`; `MSSQL_SA_PASSWORD` is not checked. `.env` is listed in `.gitignore`, so it is never committed.

### Rebuild the database
From the repository root, run:

```bash
./scripts/rebuild_database.sh
```

The script runs 10 steps in order. It checks the prerequisites, downloads the raw data if it is missing, starts the container and waits until it is healthy, loads the staging tables, creates and loads the core tables, creates the index, creates and checks the mart views, creates and tests the read-only agent login, and runs the SQL assertions. It stops at the first error and names the step that failed.

On an Apple silicon Mac with the SQL Server image already downloaded, a full run from a clean clone took 85 seconds, including the data download. On a new machine, the first run also downloads the SQL Server image, which takes longer, depending on the connection.

### Running it again
The script is safe to run again on an existing database. Raw files that are already present are not downloaded again. The staging and core tables are rebuilt from the raw files, so any change made to those tables since the last run is replaced.

### Notes
- The container is named `donor-sqlserver`, so only one copy of the project can run at a time. To stop it and keep the data, run `docker compose down`. Adding `-v` also deletes the data volume.
- SQL Server Developer edition is licensed for development and testing, not for production. Running the container accepts the SQL Server licence terms (`ACCEPT_EULA: "Y"` in `compose.yaml`).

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
- Anthropic Claude API as the language model provider
- FastAPI for the scoring service
- Streamlit for the interface
- GitHub Actions for continuous integration
- Vector search library: to be decided in Milestone 3

## Getting started

1. Rebuild the database as described in [Database](#database).
2. Instructions for the agent, the scoring API, and the interface will be added as each milestone is completed.

## Evaluation results

Results will be added in Milestone 4. The model will be evaluated with lift and calibration and compared against a baseline. The agent will be evaluated with SQL execution match, retrieval hit rate, tool selection accuracy, and a faithfulness rubric.

## Limitations and responsible use

- The data comes from a mailing campaign in the late 1990s, so findings do not describe current donors.
- No real donor data is used. The model is a demonstration and is not intended for decisions about real individuals.
- A rebuild replaces all staging and core data, including any donors added through the agent.
- A model card and a check of model performance across segments are planned and will be linked here.

## AI-assisted development

[To be completed: state accurately which AI-assisted development tools, if any, were used and for what.]

## Licence

This project is released under the terms in the [LICENSE](LICENSE) file.

## Author

Karan Singh Bains

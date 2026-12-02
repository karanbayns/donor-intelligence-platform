# Donor Intelligence Platform

An end-to-end applied AI project built on public fundraising data. It combines a SQL Server data mart, a donor propensity model, and an evaluated retrieval-augmented generation (RAG) agent.

## Problem statement

Fundraising teams keep donor and gift records in relational databases, but deciding which donors to contact and answering questions about the data normally requires an analyst to write SQL and build one-off models. Outreach budgets are limited, so contacting donors who are unlikely to give wastes resources.

This project builds an end-to-end system on public data: a SQL Server data mart, a model that ranks donors by their likelihood to give, and an AI agent that answers plain-language questions using the database, the model, and the project documentation. The agent is evaluated on a fixed set of test questions, so its accuracy is measured rather than assumed.

**Intended users.** Fundraising and outreach staff who need ranked lists and clear answers without writing SQL, and analysts who maintain the data and review the results.

**Success criteria.**
- The model outperforms a simple baseline on held-out test data.
- The agent is scored on SQL correctness, retrieval quality, tool selection, and faithfulness.
- Limitations are documented.

**Out of scope.** Real donor data, production deployment, and any use of the model for decisions about real individuals.

## Architecture

![Architecture diagram](docs/architecture.svg)

The system is designed around five components.

- **Data layer.** Public files are loaded into SQL Server and organized into staging, core, and mart schemas using T-SQL.
- **Propensity model.** A model trained on features from the mart ranks donors by likelihood to respond and is served through a scoring API.
- **AI agent.** An agent answers questions using three tools: read-only SQL access to the mart, the scoring service, and retrieval over project documents.
- **Evaluation.** A fixed set of test questions measures the agent, and the results are reported in this README.
- **Interface.** A Streamlit application for fundraising staff.

## Data

The project uses the KDD Cup 1998 dataset from the UCI Machine Learning Repository. It contains donor records from a national veterans organization, with response targets drawn from a single mailing. The learning file has 95,412 records and 481 fields, and the validation file has 96,367 records and 479 fields. Targets for the validation records are supplied in a separate file.

Citation: Parsa, I. (1998). KDD Cup 1998 [Dataset]. UCI Machine Learning Repository. https://doi.org/10.24432/C5401H

The raw data is not stored in this repository. A download script and a `DATA.md` file with the source, citation, and usage terms will be added in Milestone 1. The dataset terms require users to notify the providers when they produce results from the data.

## Milestones

| Milestone | Focus |
|---|---|
| M1 | SQL Server data foundation |
| M2 | Propensity model and scoring API |
| M3 | RAG and agent layer |
| M4 | Evaluation |
| M5 | Interface and packaging |
| M6 | Documentation and showcase |

Detailed issues are tracked on the repository's Milestones page.

## Technology

- SQL Server in a container, with T-SQL for the data layer
- Python for data processing, modelling, and the agent
- FastAPI for the scoring service
- Streamlit for the interface
- GitHub Actions for continuous integration
- Vector search library: [to be decided]
- Language model provider: [to be decided]

## Getting started

Instructions will be added when Milestone 1 delivers the one-command database rebuild.

## Evaluation results

Results will be added in Milestone 4. The model will be evaluated with lift and calibration and compared against a baseline. The agent will be evaluated with SQL execution match, retrieval hit rate, tool selection accuracy, and a faithfulness rubric.

## Limitations and responsible use

- The data comes from a mailing campaign in the late 1990s, so findings do not describe current donors.
- No real donor data is used. The model is a demonstration and is not intended for decisions about real individuals.
- A model card and a check of model performance across segments are planned and will be linked here.

## AI-assisted development

[To be completed: state accurately which AI-assisted development tools, if any, were used and for what.]

## License

[To be completed once the LICENSE file is committed.]

## Author

Karan Singh Bains

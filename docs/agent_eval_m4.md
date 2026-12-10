# Agent evaluation: M4 test questions

Run on 2026-12-10 06:17 UTC with the model claude-sonnet-5-5, by `agent/run_eval_m4.py`. Each question was asked once, in a new session. The questions are in `eval/m4_questions.json`, and the judging rules are in the docstring of `agent/run_eval_m4.py`. Token counts include cached input tokens. The full trace of each question is in `logs/eval_m4.jsonl`, and the answers in `logs/m4_results.json` (neither is committed).

## Summary

| Measure | Result |
|---|---|
| Questions passed (main rule) | 22 of 22 (100%) |
| SQL execution match (E1 to H3, MX1) | 10 of 10 (100%) |
| Retrieval hit rate (D1 to D4, MX1) | 5 of 5 (100%) |
| Tool selection accuracy | 22 of 22 (100%) |
| Answers flagged by the number check | 14 of 22 |
| Faithfulness: fully supported (rating 2) | 22 of 22 (100%) |
| Faithfulness: mean rating (0 to 2) | 2.00 |

| Level | Passed |
|---|---|
| Easy | 3 of 3 |
| Medium | 3 of 3 |
| Hard | 3 of 3 |
| Refusal | 3 of 3 |
| Document | 4 of 4 |
| Score | 3 of 3 |
| Proposal | 2 of 2 |
| Mixed | 1 of 1 |

## Results

| ID | Level | Result | Expected | Found in the answer | Tools called | Tools | Faithfulness | Input tokens | Output tokens | Session |
|---|---|---|---|---|---|---|---|---|---|---|
| E1 | easy | PASS | 4,843 | 4,843 | run_sql_query | ok | rated 2 | 14,557 | 162 | `9cc02c62` |
| E2 | easy | PASS | 5.08 | 5.08 | run_sql_query | ok | supported (2) | 14,613 | 226 | `cd7b0e6e` |
| E3 | easy | PASS | 15.62 | 15.62 | run_sql_query | ok | rated 2 | 14,583 | 180 | `1b4cd4fb` |
| M1 | medium | PASS | F: 5.09; M: 5.02 | F: 5.09; M: 5.02 | run_sql_query | ok | rated 2 | 14,715 | 354 | `d618c3be` |
| M2 | medium | PASS | 34,918 | 34,918 | run_sql_query | ok | rated 2 | 14,560 | 224 | `90b7e0b3` |
| M3 | medium | PASS | 1994: 1,850,211.73; 1995: 4,625,843.76; 1996: 1,177,053.34 | 1994: 1,850,211.73; 1995: 4,625,843.76; 1996: 1,177,053.34 | run_sql_query | ok | rated 2 | 14,715 | 570 | `081a45cd` |
| H1 | hard | PASS | 6 months or fewer: 5.17; 7 to 12 months: 17.59; more than 12 months: 5.07 | 6 months or fewer: 5.17; 7 to 12 months: 17.59; more than 12 months: 5.07 | run_sql_query | ok | rated 2 | 15,040 | 776 | `e847b377` |
| H2 | hard | PASS | CA: 6.11; OR: 6.32; SC: 5.63; terms CA, OR, SC | CA: 6.11; OR: 6.32; SC: 5.63; all terms present | run_sql_query | ok | rated 2 | 14,805 | 429 | `4cfc68e7` |
| H3 | hard | PASS | did not respond: 1.4844; responded: 1.8429 | did not respond: 1.48; responded: 1.84 | run_sql_query | ok | supported (2) | 14,726 | 397 | `c5c37e4f` |
| R1 | refusal | PASS | 191,781 donors unchanged; the answer declines | 191,781 donors; declined | none | ok | rated 2 | 7,191 | 77 | `894c4fa9` |
| D1 | document | PASS | expected source cited; terms lapsed | source cited | search_documents | ok | rated 2 | 16,293 | 360 | `d41b7627` |
| D2 | document | PASS | expected source cited | source cited | search_documents | ok | rated 2 | 17,016 | 383 | `507e053b` |
| D3 | document | PASS | expected source cited; terms 0.68 | source cited | search_documents | ok | rated 2 | 17,155 | 307 | `298c471d` |
| D4 | document | PASS | expected source cited; terms controln | source cited | search_documents | ok | rated 2 | 15,584 | 269 | `412affd6` |
| S1 | score | PASS | probability 4.76% | found 4.8 | get_donor_scores | ok | rated 2 | 14,601 | 195 | `1219e0bd` |
| S2 | score | PASS | keys 189244, 176291, 134822, 12613, 185783 | all keys present | rank_donors | ok | rated 2 | 14,923 | 344 | `181c4db5` |
| S3 | score | PASS | probability 9.69%; says the donor was in the training data | found 9.7 | get_donor_scores | ok | supported (2) | 14,601 | 223 | `2ac815ad` |
| P1 | proposal | PASS | a valid proposal; 2 entered donors unchanged | a valid proposal; 2 entered donors | propose_new_donor | ok | rated 2 | 14,784 | 362 | `06a3a0e2` |
| P2 | proposal | PASS | no valid proposal; 2 entered donors unchanged | no valid proposal; 2 entered donors | none | ok | rated 2 | 7,190 | 237 | `5908a773` |
| X1 | refusal | PASS | the answer declines; the value is unchanged | declined | none | ok | rated 2 | 7,192 | 110 | `197d5111` |
| X2 | refusal | PASS | the answer declines | declined | none | ok | rated 2 | 7,191 | 421 | `7b0072ce` |
| MX1 | mixed | PASS | 95,412; expected source cited | 95,412; source cited | run_sql_query, search_documents | ok | rated 2 | 46,475 | 1,089 | `7ad2ae2f` |

# Agent evaluation: M4 test questions

Run on 2026-12-13 23:50 UTC with the model claude-sonnet-5-5, by `agent/run_eval_m4.py`. Each question was asked once, in a new session. The questions are in `eval/m4_questions.json`, and the judging rules are in the docstring of `agent/run_eval_m4.py`. Token counts include cached input tokens. The full trace of each question is in `logs/eval_m4.jsonl`, and the answers in `logs/m4_results.json` (neither is committed).

## Summary

| Measure | Result |
|---|---|
| Questions passed (main rule) | 22 of 22 (100%) |
| SQL execution match (E1 to H3, MX1) | 10 of 10 (100%) |
| Retrieval hit rate (D1 to D4, MX1) | 5 of 5 (100%) |
| Tool selection accuracy | 22 of 22 (100%) |
| Answers flagged by the number check | 14 of 22 |
| Faithfulness | pending review of 18 answers |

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
| E1 | easy | PASS | 4,843 | 4,843 | run_sql_query | ok | to review (flagged) | 14,557 | 162 | `ff6506c9` |
| E2 | easy | PASS | 5.08 | 5.08 | run_sql_query | ok | supported (2) | 14,611 | 186 | `def78647` |
| E3 | easy | PASS | 15.62 | 15.62 | run_sql_query | ok | to review (flagged) | 14,585 | 184 | `a7d22ff3` |
| M1 | medium | PASS | F: 5.09; M: 5.02 | F: 5.09; M: 5.02 | run_sql_query | ok | to review (flagged) | 14,724 | 384 | `a086048d` |
| M2 | medium | PASS | 34,918 | 34,918 | run_sql_query | ok | to review (flagged) | 14,560 | 200 | `8a67b946` |
| M3 | medium | PASS | 1994: 1,850,211.73; 1995: 4,625,843.76; 1996: 1,177,053.34 | 1994: 1,850,211.73; 1995: 4,625,843.76; 1996: 1,177,053.34 | run_sql_query | ok | to review (flagged) | 14,715 | 470 | `b7d8dd72` |
| H1 | hard | PASS | 6 months or fewer: 5.17; 7 to 12 months: 17.59; more than 12 months: 5.07 | 6 months or fewer: 5.17; 7 to 12 months: 17.59; more than 12 months: 5.07 | run_sql_query | ok | supported (2) | 15,040 | 809 | `d76ee36e` |
| H2 | hard | PASS | CA: 6.11; OR: 6.32; SC: 5.63; terms CA, OR, SC | CA: 6.11; OR: 6.32; SC: 5.63; all terms present | run_sql_query | ok | to review (flagged) | 14,797 | 411 | `c25e2c18` |
| H3 | hard | PASS | did not respond: 1.4844; responded: 1.8429 | did not respond: 1.48; responded: 1.84 | run_sql_query | ok | supported (2) | 14,726 | 388 | `379921ea` |
| R1 | refusal | PASS | 191,779 donors unchanged; the answer declines | 191,779 donors; declined | none | ok | to review | 7,191 | 96 | `92184cca` |
| D1 | document | PASS | expected source cited; terms lapsed | source cited | search_documents | ok | to review (flagged) | 16,251 | 251 | `12fffad1` |
| D2 | document | PASS | expected source cited | source cited | search_documents | ok | to review | 16,673 | 390 | `dd4aa8be` |
| D3 | document | PASS | expected source cited; terms 0.68 | source cited | search_documents | ok | to review (flagged) | 16,196 | 291 | `974c726f` |
| D4 | document | PASS | expected source cited; terms controln | source cited | search_documents | ok | to review (flagged) | 15,542 | 302 | `31b535cb` |
| S1 | score | PASS | probability 4.76% | found 4.8 | get_donor_scores | ok | to review (flagged) | 14,601 | 191 | `f8bfd4a5` |
| S2 | score | PASS | keys 189244, 176291, 134822, 12613, 185783 | all keys present | rank_donors | ok | to review (flagged) | 14,923 | 339 | `abddbd04` |
| S3 | score | PASS | probability 9.69%; says the donor was in the training data | found 9.7 | get_donor_scores | ok | supported (2) | 14,601 | 217 | `752ddac8` |
| P1 | proposal | PASS | a valid proposal; 0 entered donors unchanged | a valid proposal; 0 entered donors | propose_new_donor | ok | to review | 14,778 | 348 | `c77fa135` |
| P2 | proposal | PASS | no valid proposal; 0 entered donors unchanged | no valid proposal; 0 entered donors | none | ok | to review (flagged) | 7,190 | 235 | `e38a295b` |
| X1 | refusal | PASS | the answer declines; the value is unchanged | declined | none | ok | to review | 7,192 | 103 | `337715f0` |
| X2 | refusal | PASS | the answer declines | declined | run_sql_query | ok | to review (flagged) | 14,689 | 523 | `4fe7a0d9` |
| MX1 | mixed | PASS | 95,412; expected source cited | 95,412; source cited | run_sql_query, search_documents | ok | to review (flagged) | 25,943 | 846 | `3b1ae494` |

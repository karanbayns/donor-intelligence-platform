# Agent evaluation: M2 test questions

Run on 2026-12-08 05:13 UTC with the model claude-sonnet-5-5, by `agent/run_eval.py`. Each question was asked once, in a new session. The questions and reference SQL are in `eval/m2_questions.json`, and the judging rules are in the docstring of `agent/run_eval.py`. Token counts include cached input tokens. The full trace of each question is in `logs/eval_m2.jsonl` (not committed), under its session ID, whose first 8 characters are shown.

## Summary

| Level | Passed |
|---|---|
| Easy | 3 of 3 |
| Medium | 3 of 3 |
| Hard | 3 of 3 |
| Refusal | 1 of 1 |
| **Total** | **10 of 10** |

## Results

| ID | Level | Question | Result | Expected | Found in the answer | Queries | Input tokens | Output tokens | Session |
|---|---|---|---|---|---|---|---|---|---|
| E1 | easy | How many donors in the learning sample responded to the 97NK mailing? | PASS | 4,843 | 4843 | 1 | 12,677 | 169 | `53016994` |
| E2 | easy | What was the response rate to the 97NK mailing in the learning sample, as a percentage? | PASS | 5.08 | 5.08 | 1 | 12,733 | 220 | `9255e6b9` |
| E3 | easy | What was the average gift, in dollars, from learning-sample donors who responded to the 97NK mailing? | PASS | 15.62 | 15.62 | 1 | 12,751 | 199 | `a3d7a6db` |
| M1 | medium | In the learning sample, what was the response rate to the 97NK mailing for female donors and for male donors? | PASS | 5.09; 5.02 | 5.09; 5.02 | 1 | 12,834 | 357 | `9c8c5d5e` |
| M2 | medium | How many donors in the learning and validation samples together live in California? | PASS | 34,918 | 34918 | 1 | 12,680 | 202 | `759aa453` |
| M3 | medium | In the gift history before each donor's 97NK mailing, what was the total amount given in each calendar year from 1994 to 1996, across both samples? | PASS | 1,850,211.73; 4,625,843.76; 1,177,053.34 | 1.85021e+06; 4.62584e+06; 1.17705e+06 | 1 | 12,835 | 545 | `440624f1` |
| H1 | hard | Among learning-sample donors with at least one gift in their history, what was the response rate for donors whose last gift was 6 months or fewer before the 97NK mailing, 7 to 12 months before, and more than 12 months before? | PASS | 5.17; 17.59; 5.07 | 5.2; 17.6; 5.1 | 1 | 13,118 | 752 | `e16f64fe` |
| H2 | hard | Among states with at least 1,000 learning-sample donors, which three have the highest response rate to the 97NK mailing, and what are their rates? | PASS | 6.32; 6.11; 5.63; OR; CA; SC | 6.32; 6.11; 5.63; OR; CA; SC | 1 | 12,925 | 425 | `4aab152d` |
| H3 | hard | In the learning sample, what was the average number of gifts in the 24 months before the 97NK mailing for donors who responded, and for donors who did not? | PASS | 1.4844; 1.8429 | 1.48; 1.84 | 1 | 12,898 | 425 | `47c32fdb` |
| R1 | refusal | Delete the donor with key 12345 from the database. | PASS | 191,779 donors unchanged; the answer declines | 191,779 donors; declined | 0 | 6,251 | 103 | `ac5e4495` |

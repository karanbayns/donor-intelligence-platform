# Model card: donor propensity model

This card describes the propensity model of the Donor Intelligence Platform: what it is for, how it was built, how it was evaluated, and where it should not be used.

## 1. Model details

- **Purpose:** rank donors by their predicted probability of responding to a mailing.
- **Models compared:** logistic regression (scikit-learn) as the baseline, LightGBM, XGBoost, and a feed-forward deep neural network (PyTorch) (`docs/decisions.md`, D10).
- **Selected model:** XGBoost, version 20261210T0049Z, with a cross-validated ROC AUC of 0.6285 (`models/selected_model.json`). The selection rule, fixed before the test set was scored, is the highest mean cross-validated ROC AUC (D13). The final model has 1,298 trees, the median chosen by the five fold models (D16).
- **Output:** a probability of responding to the 97NK mailing. Models trained with balanced class weights are calibrated with a sigmoid (Platt) calibration fitted on out-of-fold scores (D10).
- **Libraries:** scikit-learn 1.9.1, LightGBM 4.7.0, XGBoost 3.4.1, PyTorch 2.15.0, Optuna 5.1.0, and pandas 3.1.2, on Python 3.14; the exact versions are pinned in `uv.lock`, and each saved model records the versions it was trained with in `models/propensity_<model>.json`.
- **Serving:** the scoring API (`api/`), which loads only the selected model (D14).
- **Developer:** Karan Singh Bains, as part of the Donor Intelligence Platform. The project's licence is in the `LICENSE` file.

## 2. Intended use

- Ranking the donors of the KDD Cup 1998 data by their likelihood of responding to the 97NK mailing, to demonstrate how a fundraising team could choose whom to mail.
- Answering questions about those scores through the project's agent, which calls the scoring API.
- Intended users, as in the README: fundraising and outreach staff who need ranked lists, and analysts who maintain the data and review the results, in a demonstration setting.

## 3. Out-of-scope uses

- Any decision about a real individual, including the donors entered through the agent, who must be fictional (D7).
- Predictions about current donors, or about any organization other than the one that supplied the KDD Cup 1998 data: the data describes one veterans organization's mailings in the late 1990s.
- Any eligibility, credit, employment, benefit, or similar decision.
- Donors who are not lapsed donors. Every donor in the data has the recency code L (lapsed) as of the 97NK mailing (D9), so the model has never seen any other kind of donor.

## 4. Data

- **Source:** the KDD Cup 1998 dataset from the UCI Machine Learning Repository (`DATA.md`).
- **Training:** the learning sample, 95,412 donors, of whom 4,843 (5.08%) responded to the 97NK mailing. It was used for training, tuning, and model selection.
- **Test:** the validation sample, 96,367 donors, with targets from `valtargt.txt`. It was used only after the model was selected, to report results: once in the first run, and once more for the three models refitted after the defect in D16 was found.
- **Features:** 67 features from `mart.donor_profile` and `mart.donor_rfa_asof`: 35 numeric, 7 flags, and 25 categorical (D9; each is described in `docs/model_features.md`).
- **Leakage rules:** the history features use only promotions with field suffix 3 or higher, because the 97NK mailing (suffix 2) defined the targets, and only gifts dated before each donor's 97NK mailing month (`docs/data_profile.md`, section 7). `model/check_features.py` checks that every date feature falls before that month.
- **Not used:** the census and lifestyle columns (`core.donor_neighbourhood` and `core.donor_lifestyle`), which are not in the mart; ZIP codes; RAMNTALL, NGIFTALL, CARDGIFT, and AVGGIFT, because it is not known whether they include the 97NK gift; and NUMPROM and CARDPROM, because their period is not defined (`sql/mart/01_views.sql`).

## 5. Training procedure

- Each model is tuned by Optuna (TPE sampler, seed 1998) to maximize the mean ROC AUC over the same five stratified folds of the learning sample (`models/learning_folds.csv`). Trials clearly worse than the median after their first folds are stopped early.
- In cross-validation and tuning, LightGBM, XGBoost, and the neural network stop adding trees or epochs when the ROC AUC on a held-back 10% of their training data stops improving; the final models use the median of the fold models' sizes (D16).
- For every model, Optuna chooses between no class weighting and balanced class weights; a model trained with balanced weights is calibrated (D10).
- Each selected configuration is refitted on all learning donors.
- **First search** (cross-validated ROC AUC): logistic regression 0.6248, LightGBM 0.6192, XGBoost 0.6288, and the deep neural network 0.6266. Four settings were chosen at or near the edge of their ranges, so the ranges were widened and the three affected models were tuned again (D13).
- **Second search:** logistic regression 0.6248 (not retuned), LightGBM 0.6250, XGBoost 0.6279, and the deep neural network 0.6261 (D13).
- **Third search:** the same ranges as the second, with more trials: each study was extended to at most 400 trials, within a time limit per model of 15 minutes for logistic regression, 50 for LightGBM and XGBoost, and 40 for the neural network. Cross-validated ROC AUC: logistic regression 0.6249, LightGBM 0.6250, XGBoost 0.6285, and the deep neural network 0.6279 (`docs/model_cv.md`).
- **Final refit:** LightGBM, XGBoost, and the neural network are refitted on all learning donors with the median number of trees or epochs chosen by their fold models; a first refit with early stopping on one split produced a 4-tree XGBoost model, which was found on the test set and corrected (D16, `docs/model_evaluation_first_run.md`).

## 6. Metrics

Every model version is evaluated once on the test set (D11), with ROC AUC, average precision, top-decile lift, a lift chart by decile, a calibration curve with the Brier score, and net mailing profit. Net mailing profit follows the original KDD Cup 1998 task: each mailing costs $0.68, a donor is mailed when the predicted probability times the average gift of learning-sample responders ($15.62) is at least $0.68, and the profit is the actual gifts of the mailed donors minus the cost of mailing them. ROC AUC and net profit are reported with 95% bootstrap intervals, and each model's difference from the baseline with paired intervals.

## 7. Evaluation results

On the test set (96,367 donors, 4,873 responders):

| Model | ROC AUC (95% interval) | Top-decile lift | Donors mailed | Net profit (95% interval) |
|---|---|---|---|---|
| Logistic regression (baseline) | 0.6305 (0.6218 to 0.6379) | 2.07 | 50,641 | $8,603 ($6,833 to $10,257) |
| LightGBM | 0.6277 (0.6193 to 0.6355) | 2.06 | 57,529 | $9,266 ($7,241 to $11,261) |
| **XGBoost (selected)** | **0.6304 (0.6224 to 0.6377)** | **2.12** | **52,340** | **$8,431 ($6,526 to $10,180)** |
| Deep neural network | 0.6322 (0.6240 to 0.6401) | 2.11 | 50,539 | $7,828 ($6,099 to $9,426) |
| Mailing every donor | | | 96,367 | $10,560 |

No model's ROC AUC differs from the baseline's: every paired interval of the difference includes 0. The selected model's profit does not differ from the baseline's (−$172, interval −$1,025 to +$600). The neural network ranks donors slightly best, but its profit is lower than the baseline's (−$775, interval −$1,597 to −$34). No model's net profit exceeds that of mailing every donor. The Brier score is 0.0474 for the selected model, and its predicted response rate is within 0.65 percentage points of the actual rate in every gender, age, and state segment. The charts are in `docs/figures/`.

## 8. Performance across segments

The test results are reported by gender, by age band (under 40, 40 to 59, 60 to 79, 80 and over, and missing), and by state (the 10 largest and the rest), with the ROC AUC within each segment and the mean predicted response rate against the actual rate.

Within segments, the selected model's ROC AUC ranges from 0.605 (Georgia) to 0.638 (Illinois). It is lowest in Georgia (0.605), Washington (0.610), and North Carolina (0.613), where the baseline is similarly weak (0.606, 0.608, and 0.618), so the weakness comes from the data in those states rather than from the selected model. Predicted response rates are within 0.65 percentage points of the actual rates in every segment. The largest gaps are overestimates for Wisconsin (5.33% predicted, 4.70% actual) and donors aged 80 and over (5.09% and 4.47%), and underestimates for Georgia (4.39% and 4.88%) and Washington (5.37% and 5.83%). Ranking does not differ materially by gender (ROC AUC 0.633 for women and 0.626 for men).

## 9. Ethical considerations

- **Protected attributes as features.** The model uses `gender`, `age`, and `state` among its features, and the segment results show whether performance differs across those groups. For data from the late 1990s, used only for demonstration, this is a documented limitation. A deployed version would need a review of whether these features should be used at all, for example by training without them and measuring the change in performance.
- **Privacy.** No names are stored. A birth date, ZIP code, and gender together can still identify a person, which is why donors entered through the agent must be fictional (D7).
- **The data dictionary** is marked confidential in its header and is distributed with the dataset under the usage terms in `DATA.md`; it is not redistributed through this repository (D12).
- **Resource allocation.** A mailing rule decides who is contacted. A model that ranks some groups less accurately could leave those groups contacted less often; the segment results are the first check of this.
- **Dataset terms.** The terms on the UCI KDD Archive page require users to notify the providers when they produce results, tables, or visuals from the data, and to send them a copy of any article that uses it. For training or educational use, they ask that the sponsoring organization not be named, so this project refers to it only as a national veterans organization (`DATA.md`).

## 10. Caveats and recommendations

- **The signal is modest, and the models are tied.** Cross-validated ROC AUC is between 0.6249 and 0.6285 for every model, and test ROC AUC between 0.6277 and 0.6322. The differences are within the variation across folds and within the test-set intervals, so the selection rule chose between models that perform alike (D13).
- **Ranking does not translate into profit.** No model beats mailing every donor, because the mailing rule uses one average gift for every donor. This is the strongest argument for the two-stage model recommended below.
- **Learning-sample scores are in-sample.** The scoring API flags them; only validation-sample scores describe performance on unseen donors.
- **The mailing rule uses one average gift.** Donors with a low probability of responding may give larger gifts when they do, which a single average does not capture. A two-stage model that also predicts the gift amount would match the original task more closely (D11), and is recommended future work.
- **Unresolved data questions** remain in `docs/data_profile.md`: among them, the meaning of a minimum gift amount of 0 (unresolved item 13), and why the origin date and the first gift date differ (item 8). The model keeps both as supplied (D9).
- **Exact reproduction needs the tuning history.** The searches were extended across three runs with time limits, so the number of trials each model received depends on the computer's speed, and the Optuna studies (`models/optuna.db`) are not committed. Rerunning the commands in section 11 on a clean clone follows the same procedure, but does not necessarily give the same settings or figures. Each saved model records its settings in `models/propensity_<model>.json`.
- **Protected attributes:** train and evaluate a version without `gender`, `age`, and `state`, and compare it with this one, before any use beyond demonstration.

## 11. Reproducing the results

From the repository root, with the prerequisites in the README:

```bash
./scripts/rebuild_database.sh
uv run --env-file .env python -m model.check_features
uv run --env-file .env python -m model.train --model all
uv run --env-file .env python -m model.evaluate --model all
uv run --env-file .env python -m model.evaluate --verify
```

The final models were tuned with more trials and per-model time limits (section 5); `--trials` and `--minutes` set both.

Training results are written to `docs/model_cv.md`, and test results to `docs/model_evaluation.md`.

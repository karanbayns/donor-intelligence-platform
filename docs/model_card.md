# Model card: donor propensity model

This card describes the propensity model of the Donor Intelligence Platform: what it is for, how it was built, how it was evaluated, and where it should not be used. Passages marked **[To be completed]** are filled in after the second search and the test evaluation.

## 1. Model details

- **Purpose:** rank donors by their predicted probability of responding to a mailing.
- **Models compared:** logistic regression (scikit-learn) as the baseline, LightGBM, XGBoost, and a feed-forward deep neural network (PyTorch) (`docs/decisions.md`, D10).
- **Selected model:** **[To be completed: model, version, and cross-validated ROC AUC, from `models/selected_model.json`.]** The selection rule, fixed before the test set was scored, is the highest mean cross-validated ROC AUC (D13).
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
- **Test:** the validation sample, 96,367 donors, with targets from `valtargt.txt`. It was used once, after the model was selected, to report results.
- **Features:** 67 features from `mart.donor_profile` and `mart.donor_rfa_asof`: 35 numeric, 7 flags, and 25 categorical (D9; each is described in `docs/model_features.md`).
- **Leakage rules:** the history features use only promotions with field suffix 3 or higher, because the 97NK mailing (suffix 2) defined the targets, and only gifts dated before each donor's 97NK mailing month (`docs/data_profile.md`, section 7). `model/check_features.py` checks that every date feature falls before that month.
- **Not used:** the census and lifestyle columns (`core.donor_neighbourhood` and `core.donor_lifestyle`), which are not in the mart; ZIP codes; RAMNTALL, NGIFTALL, CARDGIFT, and AVGGIFT, because it is not known whether they include the 97NK gift; and NUMPROM and CARDPROM, because their period is not defined (`sql/mart/01_views.sql`).

## 5. Training procedure

- Each model is tuned by Optuna (TPE sampler, seed 1998) to maximize the mean ROC AUC over the same five stratified folds of the learning sample (`models/learning_folds.csv`). Trials clearly worse than the median after their first folds are stopped early.
- LightGBM, XGBoost, and the neural network stop adding trees or epochs when the ROC AUC on a held-back 10% of their training data stops improving.
- For every model, Optuna chooses between no class weighting and balanced class weights; a model trained with balanced weights is calibrated (D10).
- Each selected configuration is refitted on all learning donors.
- **First search** (cross-validated ROC AUC): logistic regression 0.6248, LightGBM 0.6192, XGBoost 0.6288, and the deep neural network 0.6266. Four settings were chosen at or near the edge of their ranges, so the ranges were widened and the three affected models were tuned again (D13).
- **Second search:** **[To be completed: cross-validated ROC AUC of each model, from `docs/model_cv.md`.]**

## 6. Metrics

Every model is evaluated once on the test set (D11), with ROC AUC, average precision, top-decile lift, a lift chart by decile, a calibration curve with the Brier score, and net mailing profit. Net mailing profit follows the original KDD Cup 1998 task: each mailing costs $0.68, a donor is mailed when the predicted probability times the average gift of learning-sample responders ($15.62) is at least $0.68, and the profit is the actual gifts of the mailed donors minus the cost of mailing them. ROC AUC and net profit are reported with 95% bootstrap intervals, and each model's difference from the baseline with paired intervals.

## 7. Evaluation results

**[To be completed from `docs/model_evaluation.md`: the results table, the difference from the baseline, net profit against mailing every donor, and the charts.]**

## 8. Performance across segments

The test results are reported by gender, by age band (under 40, 40 to 59, 60 to 79, 80 and over, and missing), and by state (the 10 largest and the rest), with the ROC AUC within each segment and the mean predicted response rate against the actual rate.

**[To be completed from `docs/model_evaluation.md`: any segment where the ranking is weaker, or where the predicted rate differs from the actual rate.]**

## 9. Ethical considerations

- **Protected attributes as features.** The model uses `gender`, `age`, and `state` among its features, and the segment results show whether performance differs across those groups. For data from the late 1990s, used only for demonstration, this is a documented limitation. A deployed version would need a review of whether these features should be used at all, for example by training without them and measuring the change in performance.
- **Privacy.** No names are stored. A birth date, ZIP code, and gender together can still identify a person, which is why donors entered through the agent must be fictional (D7).
- **The data dictionary** is marked confidential in its header and is distributed with the dataset under the usage terms in `DATA.md`; it is not redistributed through this repository (D12).
- **Resource allocation.** A mailing rule decides who is contacted. A model that ranks some groups less accurately could leave those groups contacted less often; the segment results are the first check of this.
- **Dataset terms.** The dataset terms require users to notify the providers when they produce results from the data (`DATA.md`).

## 10. Caveats and recommendations

- **The signal is modest.** Cross-validated ROC AUC in the first search was between 0.62 and 0.63 for every model, and the differences between models were smaller than the variation across folds.
- **Learning-sample scores are in-sample.** The scoring API flags them; only validation-sample scores describe performance on unseen donors.
- **The mailing rule uses one average gift.** Donors with a low probability of responding may give larger gifts when they do, which a single average does not capture. A two-stage model that also predicts the gift amount would match the original task more closely (D11), and is recommended future work.
- **Unresolved data questions** remain in `docs/data_profile.md`: among them, the meaning of a minimum gift amount of 0 (unresolved item 13), and why the origin date and the first gift date differ (item 8). The model keeps both as supplied (D9).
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

Training results are written to `docs/model_cv.md`, and test results to `docs/model_evaluation.md`.

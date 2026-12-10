"""The deep neural network propensity model, in PyTorch, as a scikit-learn classifier (M3-01).

NeuralNetworkClassifier is a feed-forward network: one to three hidden layers of the same
width, each followed by ReLU and dropout, and one output unit. It follows scikit-learn's
fit and predict_proba interface, so model/train.py cross-validates, calibrates, and saves it
exactly as it does the other models.

fit() holds back a stratified 10% of the data it is given, trains with Adam on mini-batches,
and keeps the weights from the epoch with the best ROC AUC on the held-back donors,
stopping after PATIENCE epochs without improvement. The same procedure is used in every
fold and for the final model.

With balanced=True, the loss gives each responder the weight of the non-responders
(pos_weight), and model/train.py calibrates the resulting scores.

This module imports PyTorch, so it must not be imported in a process that uses LightGBM
(docs/decisions.md, D10). Training runs on the CPU, which gives repeatable results.
"""

import numpy as np
import torch
from sklearn.base import BaseEstimator, ClassifierMixin
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import train_test_split

EARLY_STOPPING_FRACTION = 0.1
BATCH_SIZE = 1024
MAX_EPOCHS = 60
PATIENCE = 6


class NeuralNetworkClassifier(BaseEstimator, ClassifierMixin):
    def __init__(self, hidden_layers=2, width=64, dropout=0.2, learning_rate=1e-3,
                 weight_decay=1e-5, balanced=False, random_state=0, fixed_epochs=None):
        self.hidden_layers = hidden_layers
        self.width = width
        self.dropout = dropout
        self.learning_rate = learning_rate
        self.weight_decay = weight_decay
        self.balanced = balanced
        self.random_state = random_state
        self.fixed_epochs = fixed_epochs  # if set: that many epochs on all the data, no early stopping (D16)

    def _network(self, inputs: int) -> torch.nn.Module:
        layers, size = [], inputs
        for _ in range(self.hidden_layers):
            layers += [torch.nn.Linear(size, self.width), torch.nn.ReLU(), torch.nn.Dropout(self.dropout)]
            size = self.width
        layers.append(torch.nn.Linear(size, 1))
        return torch.nn.Sequential(*layers)

    def fit(self, features, target):
        features = np.asarray(features, dtype="float32")
        target = np.asarray(target)
        if self.fixed_epochs is not None and int(self.fixed_epochs) < 1:
            raise ValueError(f"fixed_epochs must be at least 1, not {self.fixed_epochs}")
        if self.fixed_epochs is not None:
            train_x, train_y, stop_x, stop_y = features, target, None, None
        else:
            train_x, stop_x, train_y, stop_y = train_test_split(
                features, target, test_size=EARLY_STOPPING_FRACTION, stratify=target,
                random_state=self.random_state)
        torch.manual_seed(self.random_state)
        generator = torch.Generator().manual_seed(self.random_state)

        self.network_ = self._network(features.shape[1])
        weight = float((train_y == 0).sum() / (train_y == 1).sum()) if self.balanced else 1.0
        loss_function = torch.nn.BCEWithLogitsLoss(pos_weight=torch.tensor(weight))
        optimizer = torch.optim.Adam(self.network_.parameters(), lr=self.learning_rate,
                                     weight_decay=self.weight_decay)
        inputs = torch.from_numpy(train_x)
        labels = torch.from_numpy(train_y.astype("float32"))

        best_auc, best_state, epochs_without_gain = -1.0, None, 0
        self.epochs_ = 0
        epochs = int(self.fixed_epochs) if self.fixed_epochs is not None else MAX_EPOCHS
        for epoch in range(1, epochs + 1):
            self.network_.train()
            order = torch.randperm(len(inputs), generator=generator)
            for start in range(0, len(order), BATCH_SIZE):
                batch = order[start:start + BATCH_SIZE]
                optimizer.zero_grad()
                loss = loss_function(self.network_(inputs[batch]).squeeze(1), labels[batch])
                loss.backward()
                optimizer.step()
            if self.fixed_epochs is not None:
                self.epochs_ = epoch
                continue
            auc = roc_auc_score(stop_y, self._scores(stop_x))
            if auc > best_auc:
                best_auc, epochs_without_gain, self.epochs_ = auc, 0, epoch
                best_state = {name: value.clone() for name, value in self.network_.state_dict().items()}
            else:
                epochs_without_gain += 1
                if epochs_without_gain >= PATIENCE:
                    break
        if best_state is not None:
            self.network_.load_state_dict(best_state)
        self.network_.eval()
        self.stopping_auc_ = best_auc if self.fixed_epochs is None else None
        self.classes_ = np.array([0, 1])
        return self

    def _scores(self, features: np.ndarray) -> np.ndarray:
        self.network_.eval()
        with torch.no_grad():
            logits = [self.network_(torch.from_numpy(features[start:start + 8192])).squeeze(1)
                      for start in range(0, len(features), 8192)]
        return torch.sigmoid(torch.cat(logits)).numpy().astype("float64")

    def predict_proba(self, features) -> np.ndarray:
        positive = self._scores(np.asarray(features, dtype="float32"))
        return np.column_stack([1.0 - positive, positive])

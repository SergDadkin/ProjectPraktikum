from __future__ import annotations

import os
import pickle
from typing import Optional

import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, RandomForestRegressor
from sklearn.metrics import accuracy_score, classification_report
from sklearn.model_selection import train_test_split

from src.features import build_features

LABEL_MAP = {"low": 0, "medium": 1, "high": 2}
LABEL_INV = {v: k for k, v in LABEL_MAP.items()}
SCORE_BY_CLASS = {0: 10.0, 1: 50.0, 2: 90.0}

SEED = 42


class MLModel:
    def __init__(self, regressor=None, classifier=None):
        self.regressor = regressor
        self.classifier = classifier

    @classmethod
    def train(cls, df: pd.DataFrame, include_category: bool = True) -> "MLModel":
        if "expected_risk" not in df.columns:
            raise ValueError("expected_risk нужен для обучения")

        y = df["expected_risk"].map(LABEL_MAP)
        mask = y.notna()
        df = df[mask].reset_index(drop=True)
        y = y[mask].reset_index(drop=True)

        X = build_features(df, include_category=include_category).fillna(0)

        X_tr, X_va, y_tr, y_va = train_test_split(
            X, y, test_size=0.2, random_state=SEED, stratify=y
        )

        y_tr_score = y_tr.map(SCORE_BY_CLASS).astype(float)
        reg = RandomForestRegressor(
            n_estimators=300, max_depth=8, min_samples_leaf=2,
            random_state=SEED, n_jobs=-1,
        )
        reg.fit(X_tr, y_tr_score)

        clf = GradientBoostingClassifier(
            n_estimators=200, max_depth=3, learning_rate=0.05, random_state=SEED,
        )
        clf.fit(X_tr, y_tr)

        pred_va = clf.predict(X_va)
        print("ML validation accuracy:", round(accuracy_score(y_va, pred_va), 4))
        print(classification_report(y_va, pred_va, target_names=["low", "medium", "high"], zero_division=0))

        return cls(regressor=reg, classifier=clf)

    def save(self, path: str = "artifacts/model.pkl") -> None:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            pickle.dump({"regressor": self.regressor, "classifier": self.classifier}, f)

    @classmethod
    def load(cls, path: str = "artifacts/model.pkl") -> "MLModel":
        with open(path, "rb") as f:
            obj = pickle.load(f)
        return cls(regressor=obj["regressor"], classifier=obj["classifier"])

    def predict_score(self, feats: dict) -> float:
        df = pd.DataFrame([feats])
        X = build_features(df, include_category=True).fillna(0)
        X = self._align_columns(X)
        score = float(self.regressor.predict(X)[0])
        return max(0.0, min(100.0, score))

    def predict_level(self, feats: dict) -> str:
        df = pd.DataFrame([feats])
        X = build_features(df, include_category=True).fillna(0)
        X = self._align_columns(X)
        cls = int(self.classifier.predict(X)[0])
        return LABEL_INV[cls]

    def predict_proba(self, feats: dict) -> dict:
        df = pd.DataFrame([feats])
        X = build_features(df, include_category=True).fillna(0)
        X = self._align_columns(X)
        proba = self.classifier.predict_proba(X)[0]
        return {LABEL_INV[i]: float(p) for i, p in enumerate(proba)}

    def _align_columns(self, X: pd.DataFrame) -> pd.DataFrame:
        expected = list(self.regressor.feature_names_in_) if hasattr(self.regressor, "feature_names_in_") else list(X.columns)
        for col in expected:
            if col not in X.columns:
                X[col] = 0
        return X[expected]

    def feature_importance(self) -> dict:
        if hasattr(self.classifier, "feature_importances_"):
            names = getattr(self.classifier, "feature_names_in_", None)
            imp = self.classifier.feature_importances_
            if names is not None:
                return dict(sorted(zip(names, imp), key=lambda kv: kv[1], reverse=True))
        return {}


def load_model(path: Optional[str] = None) -> MLModel:
    return MLModel.load(path or os.getenv("ML_MODEL_PATH", "artifacts/model.pkl"))
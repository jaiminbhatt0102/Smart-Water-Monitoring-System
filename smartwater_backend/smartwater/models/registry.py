"""Model factory: the five model families named in the paper, all wrapped as multi-label classifiers."""
from __future__ import annotations
from sklearn.ensemble import HistGradientBoostingClassifier, RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.multioutput import MultiOutputClassifier
from sklearn.neural_network import MLPClassifier
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from sklearn.svm import SVC
from sklearn.tree import DecisionTreeClassifier

MODEL_NAMES = ["decision_tree", "random_forest", "gradient_boosting", "svm", "mlp"]


def build_model(name: str, random_state: int = 42):
    imp = ("imputer", SimpleImputer(strategy="median"))
    sc = ("scaler", StandardScaler())
    if name == "decision_tree":
        return Pipeline([imp, ("clf", DecisionTreeClassifier(max_depth=14, min_samples_leaf=5,
                                                             class_weight="balanced", random_state=random_state))])
    if name == "random_forest":
        return Pipeline([imp, ("clf", RandomForestClassifier(n_estimators=150, min_samples_leaf=3, n_jobs=-1,
                                                             class_weight="balanced_subsample",
                                                             random_state=random_state))])
    if name == "gradient_boosting":
        base = HistGradientBoostingClassifier(max_iter=150, learning_rate=0.1, class_weight="balanced",
                                              random_state=random_state)
        return Pipeline([imp, ("clf", MultiOutputClassifier(base, n_jobs=-1))])
    if name == "svm":
        base = SVC(kernel="rbf", C=3.0, gamma="scale", class_weight="balanced", probability=False)
        return Pipeline([imp, sc, ("clf", MultiOutputClassifier(base, n_jobs=-1))])
    if name == "mlp":
        return Pipeline([imp, sc, ("clf", MLPClassifier(hidden_layer_sizes=(64, 32), early_stopping=True,
                                                        max_iter=200, random_state=random_state))])
    raise ValueError(f"unknown model '{name}'. choose from {MODEL_NAMES}")

"""Train, compare and evaluate candidate models for Normal / Warning / Critical classification.

Run from the repository root:

    python ml/training/train.py            # full experiment (≈10-20 minutes on a laptop)
    python ml/training/train.py --quick    # small smoke run for testing the pipeline

Everything is seeded; re-running produces the same data, splits and metrics.
ALL DATA IS SYNTHETIC (see smartvitals_core.generator).

Method
------
* Split BY PATIENT into train / validation / test (no patient appears in two sets), so the test
  score measures performance on unseen patients and is not inflated by near-duplicate
  consecutive readings (data leakage).
* Candidates: adapted-NEWS2 rules (baseline), logistic regression, decision tree, random forest,
  histogram gradient boosting. Isolation Forest is evaluated separately as an unsupervised
  anomaly detector because it does not output three classes.
* Hyperparameters are chosen on the validation set (macro F1).
* Selection criteria, fixed before the experiment (Stage 2 document §1.5):
  (1) Critical recall >= 0.95, (2) macro F1, (3) Warning/Critical precision, (4) explainability,
  (5) latency/size. Each model's Critical decision threshold is tuned on the VALIDATION set to
  reach the recall target; the model with the best validation macro F1 at that threshold wins.
  The TEST set is used once, for reporting.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import sklearn  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest, RandomForestClassifier  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import (  # noqa: E402
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_recall_curve,
    precision_recall_fscore_support,
    roc_auc_score,
)
from sklearn.inspection import permutation_importance  # noqa: E402
from sklearn.model_selection import GroupKFold, GroupShuffleSplit  # noqa: E402
from sklearn.pipeline import make_pipeline  # noqa: E402
from sklearn.preprocessing import StandardScaler  # noqa: E402
from sklearn.tree import DecisionTreeClassifier  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from dataset import build_dataset  # noqa: E402

from smartvitals_core import rules  # noqa: E402
from smartvitals_core.features import DELTA_FEATURES, FEATURE_NAMES  # noqa: E402
from smartvitals_core.generator import StreamConfig, make_cohort, profiles_frame, simulate_cohort  # noqa: E402
from smartvitals_core.vitals import CLASSES, VITALS  # noqa: E402

SEED = 42
RECALL_TARGET = 0.95
MODEL_DIR = ROOT / "ml" / "models"
REPORT_DIR = ROOT / "ml" / "reports"
FIG_DIR = REPORT_DIR / "figures"
DATA_DIR = ROOT / "ml" / "data"


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%H:%M:%S')}] {msg}", flush=True)


def predict_with_threshold(proba: np.ndarray, t: float | None) -> np.ndarray:
    """CRITICAL if p(critical) >= t, else the more likely of NORMAL/WARNING. t=None -> argmax."""
    if t is None:
        return proba.argmax(1)
    pred = proba[:, :2].argmax(1)
    pred[proba[:, 2] >= t] = 2
    return pred


def tune_critical_threshold(y: np.ndarray, proba: np.ndarray, target: float = RECALL_TARGET) -> float:
    """Largest threshold whose Critical recall on (validation) data is >= target."""
    best = 0.05
    for t in np.round(np.arange(0.95, 0.04, -0.01), 2):
        pred = predict_with_threshold(proba, float(t))
        rec = ((pred == 2) & (y == 2)).sum() / max((y == 2).sum(), 1)
        if rec >= target:
            best = float(t)
            break
    return best


def metrics_block(y: np.ndarray, pred: np.ndarray) -> dict:
    p, r, f, s = precision_recall_fscore_support(y, pred, labels=[0, 1, 2], zero_division=0)
    return {
        "accuracy": round(float(accuracy_score(y, pred)), 4),
        "macro_precision": round(float(p.mean()), 4),
        "macro_recall": round(float(r.mean()), 4),
        "macro_f1": round(float(f1_score(y, pred, average="macro")), 4),
        "weighted_f1": round(float(f1_score(y, pred, average="weighted")), 4),
        "per_class": {
            CLASSES[i]: {"precision": round(float(p[i]), 4), "recall": round(float(r[i]), 4), "f1": round(float(f[i]), 4), "support": int(s[i])}
            for i in range(3)
        },
        "confusion_matrix": confusion_matrix(y, pred, labels=[0, 1, 2]).tolist(),
    }


def plot_confusion(cm: list, title: str, path: Path) -> None:
    cm = np.array(cm)
    norm = cm / cm.sum(1, keepdims=True).clip(min=1)
    fig, ax = plt.subplots(figsize=(4.6, 4))
    ax.imshow(norm, cmap="Blues", vmin=0, vmax=1)
    for i in range(3):
        for j in range(3):
            ax.text(j, i, f"{cm[i, j]}\n({norm[i, j]:.0%})", ha="center", va="center", fontsize=8, color="white" if norm[i, j] > 0.6 else "black")
    ax.set_xticks(range(3), CLASSES, fontsize=8)
    ax.set_yticks(range(3), CLASSES, fontsize=8)
    ax.set_xlabel("Predicted")
    ax.set_ylabel("Actual (latent label)")
    ax.set_title(title, fontsize=9)
    fig.tight_layout()
    fig.savefig(path, dpi=150)
    plt.close(fig)


def main(quick: bool = False) -> None:
    t0 = time.time()
    for d in (MODEL_DIR, REPORT_DIR, FIG_DIR, DATA_DIR / "raw", DATA_DIR / "processed"):
        d.mkdir(parents=True, exist_ok=True)
    n_patients, n_steps = (24, 1440) if quick else (80, 2880)

    # ------------------------------------------------------------------ data
    log(f"Generating synthetic cohort: {n_patients} patients x {n_steps} readings (seed {SEED})")
    profiles = make_cohort(n_patients, SEED)
    raw = simulate_cohort(profiles, n_steps, SEED)
    profiles_frame(profiles).to_csv(DATA_DIR / "raw" / "synthetic_patients.csv", index=False)
    raw.to_csv(DATA_DIR / "raw" / "synthetic_readings.csv.gz", index=False)
    data_hash = hashlib.sha256(pd.util.hash_pandas_object(raw, index=False).values.tobytes()).hexdigest()[:16]

    log("Running data-quality layer and feature engineering")
    ds = build_dataset(profiles, raw)
    quality_counts = ds["quality_status"].value_counts().to_dict()
    clf = ds[ds["quality_status"].isin(["VALID", "LATE"])].reset_index(drop=True)
    feat_cols = [f"f_{c}" for c in FEATURE_NAMES]
    X = clf[feat_cols].to_numpy(dtype=float)
    y = clf["label"].to_numpy(dtype=int)
    groups = clf["patient_key"].to_numpy()

    # ------------------------------------------------------------------ split by patient
    gss = GroupShuffleSplit(n_splits=1, test_size=0.30, random_state=SEED)
    tr_idx, rest_idx = next(gss.split(X, y, groups))
    gss2 = GroupShuffleSplit(n_splits=1, test_size=0.50, random_state=SEED)
    va_rel, te_rel = next(gss2.split(X[rest_idx], y[rest_idx], groups[rest_idx]))
    va_idx, te_idx = rest_idx[va_rel], rest_idx[te_rel]
    assert not (set(groups[tr_idx]) & set(groups[te_idx])) and not (set(groups[tr_idx]) & set(groups[va_idx]))
    split_info = {
        name: {"patients": int(len(set(groups[idx]))), "rows": int(len(idx)), "class_counts": {CLASSES[k]: int(v) for k, v in zip(*np.unique(y[idx], return_counts=True))}}
        for name, idx in (("train", tr_idx), ("validation", va_idx), ("test", te_idx))
    }
    split_info["test_patient_keys"] = sorted(set(groups[te_idx]))
    log(f"Split: {json.dumps({k: v['rows'] for k, v in split_info.items() if k != 'test_patient_keys'})}")
    Xtr, ytr, Xva, yva, Xte, yte = X[tr_idx], y[tr_idx], X[va_idx], y[va_idx], X[te_idx], y[te_idx]

    # ------------------------------------------------------------------ candidates + tuning on validation
    rf_trees = 60 if quick else 150
    grids = {
        "LogisticRegression": [dict(C=c) for c in (0.1, 1.0)],
        "DecisionTree": [dict(max_depth=d, min_samples_leaf=20) for d in (6, 10, 14)],
        "RandomForest": [dict(max_depth=d, min_samples_leaf=m) for d in (14, 22) for m in (3, 10)],
        "HistGradientBoosting": [dict(learning_rate=lr, max_leaf_nodes=31) for lr in (0.05, 0.15)],
    }

    def build(name: str, params: dict):
        if name == "LogisticRegression":
            return make_pipeline(StandardScaler(), LogisticRegression(class_weight="balanced", max_iter=2000, random_state=SEED, **params))
        if name == "DecisionTree":
            return DecisionTreeClassifier(class_weight="balanced", random_state=SEED, **params)
        if name == "RandomForest":
            return RandomForestClassifier(n_estimators=rf_trees, class_weight="balanced_subsample", n_jobs=-1, random_state=SEED, **params)
        if name == "HistGradientBoosting":
            return HistGradientBoostingClassifier(class_weight="balanced", max_iter=300, early_stopping=True, random_state=SEED, **params)
        raise ValueError(name)

    results: dict = {}
    fitted: dict = {}
    for name, grid in grids.items():
        best = None
        for params in grid:
            ts = time.time()
            m = build(name, params).fit(Xtr, ytr)
            fit_s = time.time() - ts
            f1v = f1_score(yva, m.predict(Xva), average="macro")
            log(f"  {name} {params}: val macro-F1 {f1v:.4f} ({fit_s:.1f}s)")
            if best is None or f1v > best[0]:
                best = (f1v, params, m, fit_s)
        f1v, params, m, fit_s = best
        pva = m.predict_proba(Xva)
        thr = tune_critical_threshold(yva, pva)
        val_tuned = metrics_block(yva, predict_with_threshold(pva, thr))
        pte = m.predict_proba(Xte)
        # latency: single-reading predictions, as in the live system
        lat = []
        for i in range(200):
            s = time.perf_counter()
            m.predict_proba(Xte[i : i + 1])
            lat.append((time.perf_counter() - s) * 1000)
        tmp = MODEL_DIR / f"_tmp_{name}.joblib"
        joblib.dump(m, tmp)
        size_kb = tmp.stat().st_size / 1024
        tmp.unlink()
        results[name] = {
            "params": params,
            "fit_seconds": round(fit_s, 2),
            "validation_macro_f1_argmax": round(float(f1v), 4),
            "critical_threshold": thr,
            "validation_tuned": val_tuned,
            "test_argmax": metrics_block(yte, pte.argmax(1)),
            "test_tuned": metrics_block(yte, predict_with_threshold(pte, thr)),
            "test_critical_average_precision": round(float(average_precision_score(yte == 2, pte[:, 2])), 4),
            "median_latency_ms": round(float(np.median(lat)), 3),
            "model_size_kb": round(size_kb, 1),
        }
        fitted[name] = (m, pte)

    # Rules baseline (no training, no threshold).
    raw_vals = clf[list(VITALS)].copy()
    raw_vals.loc[clf["conditions"].str.contains("DM") == False, "glucose_mg_dl"] = np.nan  # noqa: E712
    rule_pred = rules.classify_frame(raw_vals)
    results["Rules_NEWS2_adapted"] = {
        "params": {},
        "validation_tuned": metrics_block(yva, rule_pred[va_idx]),
        "test_argmax": metrics_block(yte, rule_pred[te_idx]),
        "test_tuned": metrics_block(yte, rule_pred[te_idx]),
        "critical_threshold": None,
    }

    # ------------------------------------------------------------------ selection (validation only)
    ml_names = list(grids)
    selection_table = sorted(
        ((n, results[n]["validation_tuned"]["per_class"]["CRITICAL"]["recall"], results[n]["validation_tuned"]["macro_f1"]) for n in ml_names),
        key=lambda r: (r[1] >= RECALL_TARGET, r[2]),
        reverse=True,
    )
    selected = selection_table[0][0]
    log(f"Selected on validation: {selected}  (table: {selection_table})")

    # ------------------------------------------------------------------ cross-validation for stability (train+val patients)
    cv_idx = np.concatenate([tr_idx, va_idx])
    gkf = GroupKFold(n_splits=3 if quick else 5)
    cv_scores = {}
    for name in ("DecisionTree", "RandomForest", "HistGradientBoosting"):
        scores, crit_rec = [], []
        for ftr, fte in gkf.split(X[cv_idx], y[cv_idx], groups[cv_idx]):
            m = build(name, results[name]["params"]).fit(X[cv_idx][ftr], y[cv_idx][ftr])
            pr = m.predict(X[cv_idx][fte])
            scores.append(f1_score(y[cv_idx][fte], pr, average="macro"))
            yy = y[cv_idx][fte]
            crit_rec.append(((pr == 2) & (yy == 2)).sum() / max((yy == 2).sum(), 1))
        cv_scores[name] = {
            "macro_f1_mean": round(float(np.mean(scores)), 4),
            "macro_f1_std": round(float(np.std(scores)), 4),
            "critical_recall_mean": round(float(np.mean(crit_rec)), 4),
            "critical_recall_std": round(float(np.std(crit_rec)), 4),
            "folds": len(scores),
        }
        log(f"  CV {name}: {cv_scores[name]}")

    # ------------------------------------------------------------------ Isolation Forest (unsupervised)
    delta_cols = [f"f_{c}" for c in DELTA_FEATURES]
    D = clf[delta_cols].to_numpy(dtype=float)
    iso = IsolationForest(n_estimators=200, contamination="auto", random_state=SEED, n_jobs=-1)
    iso.fit(D[tr_idx][ytr == 0])
    s_va, s_te = -iso.score_samples(D[va_idx]), -iso.score_samples(D[te_idx])
    # threshold: 95th percentile of validation NORMAL scores (≈5% false-positive rate on normals)
    iso_thr = float(np.percentile(s_va[yva == 0], 95))
    abn_te = yte >= 1
    flag = s_te >= iso_thr
    iso_res = {
        "trained_on": "NORMAL training readings only (unsupervised; labels not used for fitting)",
        "features": DELTA_FEATURES,
        "score_threshold_p95_val_normals": round(iso_thr, 4),
        "test_roc_auc_abnormal_vs_normal": round(float(roc_auc_score(abn_te, s_te)), 4),
        "test_average_precision_abnormal": round(float(average_precision_score(abn_te, s_te)), 4),
        "test_precision_at_threshold": round(float((flag & abn_te).sum() / max(flag.sum(), 1)), 4),
        "test_recall_at_threshold": round(float((flag & abn_te).sum() / max(abn_te.sum(), 1)), 4),
        "test_recall_critical_at_threshold": round(float((flag & (yte == 2)).sum() / max((yte == 2).sum(), 1)), 4),
    }
    log(f"Isolation Forest: {iso_res}")

    # ------------------------------------------------------------------ selected model: deeper analysis on TEST
    sel_model, sel_pte = fitted[selected]
    sel_thr = results[selected]["critical_threshold"]
    sel_pred = predict_with_threshold(sel_pte, sel_thr)
    te_meta = clf.iloc[te_idx].reset_index(drop=True)

    subgroup = {}
    for label, mask in {
        "age_<50": te_meta["age"] < 50,
        "age_50-69": (te_meta["age"] >= 50) & (te_meta["age"] < 70),
        "age_70+": te_meta["age"] >= 70,
        "has_HTN": te_meta["conditions"].str.contains("HTN"),
        "has_diabetes": te_meta["conditions"].str.contains("DM"),
        "has_AF": te_meta["conditions"].str.contains("AF"),
        "during_activity_burst": te_meta["activity"].astype(bool),
    }.items():
        m = mask.to_numpy()
        if m.sum() == 0:
            continue
        yy, pp = yte[m], sel_pred[m]
        subgroup[label] = {
            "rows": int(m.sum()),
            "patients": int(te_meta.loc[m, "patient_key"].nunique()),
            "macro_f1": round(float(f1_score(yy, pp, average="macro", labels=[0, 1, 2], zero_division=0)), 4),
            "critical_recall": round(float(((pp == 2) & (yy == 2)).sum() / max((yy == 2).sum(), 1)), 4) if (yy == 2).any() else None,
            "false_positive_rate_on_normal": round(float(((pp >= 1) & (yy == 0)).sum() / max((yy == 0).sum(), 1)), 4),
        }
    by_episode = {}
    for ep, g in te_meta.groupby("episode_type"):
        if ep == "":
            continue
        idx = g.index.to_numpy()
        yy, pp = yte[idx], sel_pred[idx]
        by_episode[ep] = {
            "rows": int(len(idx)),
            "critical_rows": int((yy == 2).sum()),
            "critical_recall": round(float(((pp == 2) & (yy == 2)).sum() / max((yy == 2).sum(), 1)), 4) if (yy == 2).any() else None,
            "warning_or_above_recall": round(float(((pp >= 1) & (yy >= 1)).sum() / max((yy >= 1).sum(), 1)), 4) if (yy >= 1).any() else None,
        }

    # Robustness: unseen "stress" cohort with 1.5x noise and 3x fault rate.
    log("Robustness cohort: new patients, 1.5x noise, 3x faults")
    rob_profiles = make_cohort(12 if quick else 20, SEED + 1000)
    rob_raw = simulate_cohort(rob_profiles, 1440, SEED + 1000, StreamConfig(noise_scale=1.5, fault_scale=3.0))
    rob = build_dataset(rob_profiles, rob_raw)
    rob_c = rob[rob["quality_status"].isin(["VALID", "LATE"])]
    rp = predict_with_threshold(sel_model.predict_proba(rob_c[feat_cols].to_numpy(dtype=float)), sel_thr)
    rob_vals = rob_c[list(VITALS)].copy()
    robustness = {
        "description": "20 new synthetic patients, 1 day each, measurement noise x1.5, fault rate x3",
        "selected_model": metrics_block(rob_c["label"].to_numpy(), rp),
        "rules_baseline": metrics_block(rob_c["label"].to_numpy(), rules.classify_frame(rob_vals)),
        "quality_status_counts": rob["quality_status"].value_counts().to_dict(),
    }

    # Data-quality layer evaluation against injected faults (ground truth known).
    flagged = ~ds["quality_status"].isin(["VALID", "LATE"])
    is_fault = ds["fault"].fillna("") != ""
    quality_eval = {
        "readings": int(len(ds)),
        "status_counts": {k: int(v) for k, v in quality_counts.items()},
        "fault_counts": {k: int(v) for k, v in ds.loc[is_fault, "fault"].value_counts().items()},
        "detection_recall_by_fault": {
            k: round(float(flagged[ds["fault"] == k].mean()), 4) for k in ds.loc[is_fault, "fault"].unique()
        },
        "precision_flagged_are_true_faults": round(float((flagged & is_fault).sum() / max(flagged.sum(), 1)), 4),
        "clean_readings_wrongly_flagged": int((flagged & ~is_fault).sum()),
        "clean_critical_readings_wrongly_flagged": int((flagged & ~is_fault & (ds["label"] == 2)).sum()),
        "clean_critical_readings_total": int((~is_fault & (ds["label"] == 2)).sum()),
        "faulty_readings_passed_as_valid": int((~flagged & is_fault).sum()),
    }
    log(f"Quality layer: {quality_eval}")

    # Feature importance: permutation importance on a test subsample (model-agnostic, so it works
    # for every candidate; impurity importances are biased and unavailable for gradient boosting).
    log("Permutation importance (selected model, 6000 test rows, 3 repeats)")
    rs = np.random.default_rng(SEED)
    sub = rs.choice(len(Xte), size=min(6000, len(Xte)), replace=False)
    pi = permutation_importance(sel_model, Xte[sub], yte[sub], scoring="f1_macro", n_repeats=3, random_state=SEED, n_jobs=1)
    importances = sorted(zip(FEATURE_NAMES, pi.importances_mean.round(5).tolist()), key=lambda r: -r[1])

    # ------------------------------------------------------------------ figures
    log("Writing figures")
    for name in list(grids) + ["Rules_NEWS2_adapted"]:
        plot_confusion(results[name]["test_tuned"]["confusion_matrix"], f"{name} — test set", FIG_DIR / f"confusion_{name}.png")
    fig, ax = plt.subplots(figsize=(5.5, 4.2))
    for name in grids:
        pr, rc, _ = precision_recall_curve(yte == 2, fitted[name][1][:, 2])
        ax.plot(rc, pr, label=f"{name} (AP {results[name]['test_critical_average_precision']:.3f})", lw=1.4)
    rb = results["Rules_NEWS2_adapted"]["test_tuned"]["per_class"]["CRITICAL"]
    ax.scatter([rb["recall"]], [rb["precision"]], marker="x", color="black", label="Rules baseline (single point)", zorder=5)
    ax.set_xlabel("Recall (CRITICAL)")
    ax.set_ylabel("Precision (CRITICAL)")
    ax.set_title("Precision-recall for CRITICAL, test patients", fontsize=10)
    ax.legend(fontsize=7, loc="lower left")
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "pr_curve_critical.png", dpi=150)
    plt.close(fig)

    names = list(grids) + ["Rules_NEWS2_adapted"]
    mf1 = [results[n]["test_tuned"]["macro_f1"] for n in names]
    crec = [results[n]["test_tuned"]["per_class"]["CRITICAL"]["recall"] for n in names]
    cprec = [results[n]["test_tuned"]["per_class"]["CRITICAL"]["precision"] for n in names]
    fig, ax = plt.subplots(figsize=(7, 3.8))
    xs = np.arange(len(names))
    ax.bar(xs - 0.27, mf1, 0.27, label="Macro F1")
    ax.bar(xs, crec, 0.27, label="Critical recall")
    ax.bar(xs + 0.27, cprec, 0.27, label="Critical precision")
    ax.set_xticks(xs, [n.replace("_NEWS2_adapted", "\n(NEWS2-adapted)") for n in names], fontsize=7)
    ax.set_ylim(0, 1.05)
    ax.legend(fontsize=7)
    ax.set_title("Model comparison on unseen test patients (tuned thresholds)", fontsize=10)
    ax.grid(axis="y", alpha=0.3)
    fig.tight_layout()
    fig.savefig(FIG_DIR / "model_comparison.png", dpi=150)
    plt.close(fig)

    if importances:
        top = importances[:15][::-1]
        fig, ax = plt.subplots(figsize=(5.5, 4.5))
        ax.barh([t[0] for t in top], [t[1] for t in top])
        ax.set_title(f"{selected}: top 15 permutation importances\n(drop in test macro F1 when a feature is shuffled)", fontsize=9)
        ax.tick_params(labelsize=7)
        fig.tight_layout()
        fig.savefig(FIG_DIR / "feature_importance.png", dpi=150)
        plt.close(fig)

    # Example trajectory figure (test patient with a critical episode).
    ex_key = te_meta.loc[te_meta["label"] == 2, "patient_key"].iloc[0]
    ex = ds[ds["patient_key"] == ex_key]
    crit_steps = ex.loc[ex["label"] == 2, "step"]
    lo_s, hi_s = max(int(crit_steps.min()) - 150, 0), int(crit_steps.min()) + 250
    ex = ex[(ex["step"] >= lo_s) & (ex["step"] <= hi_s)]
    fig, axes = plt.subplots(4, 1, figsize=(7, 6), sharex=True)
    for ax, v in zip(axes, ("heart_rate", "spo2", "systolic_bp", "temperature_c")):
        ax.plot(ex["step"], ex[v], lw=0.8)
        ax.set_ylabel(v, fontsize=7)
        for s in ex.loc[ex["label"] == 2, "step"]:
            ax.axvspan(s - 0.5, s + 0.5, color="red", alpha=0.08, lw=0)
        for s in ex.loc[ex["label"] == 1, "step"]:
            ax.axvspan(s - 0.5, s + 0.5, color="orange", alpha=0.08, lw=0)
    axes[0].set_title(f"Synthetic patient {ex_key}: latent WARNING (orange) and CRITICAL (red) periods", fontsize=9)
    axes[-1].set_xlabel("reading step (1 step = 1 simulated minute)")
    fig.tight_layout()
    fig.savefig(FIG_DIR / "example_trajectory.png", dpi=150)
    plt.close(fig)

    # ------------------------------------------------------------------ save deployable artefacts
    version = f"rf-{datetime.now(timezone.utc).strftime('%Y%m%d')}-{data_hash[:6]}" if selected == "RandomForest" else f"{selected.lower()}-{data_hash[:6]}"
    bundle = {
        "model": sel_model,
        "algorithm": selected,
        "version": version,
        "feature_names": FEATURE_NAMES,
        "classes": list(CLASSES),
        "critical_threshold": sel_thr,
        "params": results[selected]["params"],
        "sklearn_version": sklearn.__version__,
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }
    joblib.dump(bundle, MODEL_DIR / "smartvitals_classifier.joblib", compress=3)
    joblib.dump(
        {"model": iso, "features": DELTA_FEATURES, "threshold": iso_thr, "sklearn_version": sklearn.__version__},
        MODEL_DIR / "isolation_forest.joblib",
        compress=3,
    )
    meta = {
        "version": version,
        "algorithm": selected,
        "params": results[selected]["params"],
        "critical_threshold": sel_thr,
        "feature_names": FEATURE_NAMES,
        "trained_at": bundle["trained_at"],
        "sklearn_version": sklearn.__version__,
        "dataset": {"synthetic": True, "patients": n_patients, "steps_per_patient": n_steps, "seed": SEED, "sha256_16": data_hash},
        "test_metrics": results[selected]["test_tuned"],
        "model_size_kb_uncompressed": results[selected]["model_size_kb"],
        "median_latency_ms": results[selected]["median_latency_ms"],
    }
    (MODEL_DIR / "model_metadata.json").write_text(json.dumps(meta, indent=2))

    all_metrics = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "quick_mode": quick,
        "runtime_seconds": round(time.time() - t0, 1),
        "environment": {"python": sys.version.split()[0], "sklearn": sklearn.__version__, "numpy": np.__version__, "pandas": pd.__version__},
        "dataset": meta["dataset"],
        "split": split_info,
        "recall_target": RECALL_TARGET,
        "candidates": results,
        "selection_on_validation": [{"model": n, "val_critical_recall": r, "val_macro_f1": f} for n, r, f in selection_table],
        "selected_model": selected,
        "cross_validation": cv_scores,
        "isolation_forest": iso_res,
        "subgroups_selected_model_test": subgroup,
        "subgroup_note": "macro_f1 is not meaningful for 'during_activity_burst' (all readings are latent NORMAL); use the false-positive rate.",
        "by_episode_type_selected_model_test": by_episode,
        "robustness": robustness,
        "data_quality_layer": quality_eval,
        "feature_importance_top20": importances[:20] if importances else None,
    }
    (REPORT_DIR / "metrics.json").write_text(json.dumps(all_metrics, indent=2, default=str))

    lines = [
        "| Model | Test accuracy | Macro P | Macro R | Macro F1 | Critical P | Critical R | Critical F1 | Crit. threshold | Latency (ms) |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for n in names:
        tt = results[n]["test_tuned"]
        c = tt["per_class"]["CRITICAL"]
        lines.append(
            f"| {n} | {tt['accuracy']:.3f} | {tt['macro_precision']:.3f} | {tt['macro_recall']:.3f} | {tt['macro_f1']:.3f} | {c['precision']:.3f} | {c['recall']:.3f} | {c['f1']:.3f} | {results[n]['critical_threshold'] if results[n]['critical_threshold'] is not None else '—'} | {results[n].get('median_latency_ms', '—')} |"
        )
    (REPORT_DIR / "model_comparison.md").write_text("\n".join(lines) + "\n")
    log(f"Done in {time.time() - t0:.0f}s. Selected {selected}; artefacts in {MODEL_DIR}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true", help="small smoke-test run")
    main(ap.parse_args().quick)

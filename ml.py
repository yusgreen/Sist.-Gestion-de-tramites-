"""Modelos de Machine Learning del sistema (entrenamiento, carga y prediccion)."""
import json
import os
import threading

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import GradientBoostingRegressor, RandomForestClassifier
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (accuracy_score, f1_score, mean_absolute_error,
                             mean_squared_error, precision_score, r2_score,
                             recall_score, roc_auc_score)
from sklearn.metrics.pairwise import cosine_similarity
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

import config
from data_gen import TIPOS, generar_documentos, generar_tramites

NUM = ["plazo", "dias_transcurridos", "num_derivaciones", "docs_faltantes", "carga_area", "ratio_plazo"]
CAT = ["tipo"]
_modelos = {}
_lock = threading.Lock()


def features(df):
    df = df.copy()
    df["ratio_plazo"] = df["dias_transcurridos"] / df["plazo"]
    return df[CAT + NUM]


def _preproc():
    return ColumnTransformer([("tipo", OneHotEncoder(handle_unknown="ignore"), CAT)], remainder="passthrough")


def entrenar():
    os.makedirs(config.MODELS_DIR, exist_ok=True)
    metricas = {}

    # 1) Priorizacion de tramites criticos (clasificacion)
    df = generar_tramites()
    X, y = features(df), df["critico"]
    Xtr, Xte, ytr, yte = train_test_split(X, y, test_size=0.2, random_state=42, stratify=y)
    prio = Pipeline([("p", _preproc()), ("m", RandomForestClassifier(
        n_estimators=200, class_weight="balanced", random_state=42, n_jobs=-1))]).fit(Xtr, ytr)
    pred, proba = prio.predict(Xte), prio.predict_proba(Xte)[:, 1]
    metricas["prioridad"] = {
        "accuracy": accuracy_score(yte, pred), "precision": precision_score(yte, pred),
        "recall": recall_score(yte, pred), "f1": f1_score(yte, pred), "roc_auc": roc_auc_score(yte, proba)}

    # 2) Estimacion del tiempo total de atencion (regresion)
    Xtr, Xte, ytr, yte = train_test_split(X, df["dias_totales"], test_size=0.2, random_state=42)
    tiempo = Pipeline([("p", _preproc()), ("m", GradientBoostingRegressor(random_state=42))]).fit(Xtr, ytr)
    p = tiempo.predict(Xte)
    metricas["tiempo"] = {"mae_dias": mean_absolute_error(yte, p),
                          "rmse_dias": float(np.sqrt(mean_squared_error(yte, p))), "r2": r2_score(yte, p)}

    # 3) Clasificacion de documentos (TF-IDF + Regresion Logistica)
    docs = generar_documentos()
    Xtr, Xte, ytr, yte = train_test_split(docs["texto"], docs["clase"], test_size=0.2,
                                          random_state=42, stratify=docs["clase"])
    clf = Pipeline([("tfidf", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
                    ("m", LogisticRegression(max_iter=1000))]).fit(Xtr, ytr)
    p = clf.predict(Xte)
    metricas["documentos"] = {"accuracy": accuracy_score(yte, p), "f1_macro": f1_score(yte, p, average="macro")}

    joblib.dump(prio, os.path.join(config.MODELS_DIR, "prioridad.joblib"))
    joblib.dump(tiempo, os.path.join(config.MODELS_DIR, "tiempo.joblib"))
    joblib.dump(clf, os.path.join(config.MODELS_DIR, "documentos.joblib"))
    metricas = {k: {m: round(float(v), 4) for m, v in d.items()} for k, d in metricas.items()}
    with open(os.path.join(config.MODELS_DIR, "metricas.json"), "w") as f:
        json.dump(metricas, f, indent=2)
    _modelos.clear()
    return metricas


def _cargar(nombre):
    if nombre not in _modelos:
        with _lock:
            if nombre not in _modelos:
                ruta = os.path.join(config.MODELS_DIR, f"{nombre}.joblib")
                if not os.path.exists(ruta):
                    entrenar()
                _modelos[nombre] = joblib.load(ruta)
    return _modelos[nombre]


def metricas_modelos():
    ruta = os.path.join(config.MODELS_DIR, "metricas.json")
    if not os.path.exists(ruta):
        entrenar()
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        entrenar()
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)


def evaluar_tramites(filas):
    """filas: lista de dicts con tipo, dias_transcurridos, num_derivaciones, docs_faltantes, carga_area.
    Devuelve [(prob_critico, es_critico, dias_estimados)]."""
    if not filas:
        return []
    df = pd.DataFrame(filas)
    df["plazo"] = df["tipo"].map(lambda t: TIPOS.get(t, {}).get("plazo", 15))
    X = features(df)
    probs = _cargar("prioridad").predict_proba(X)[:, 1]
    dias = _cargar("tiempo").predict(X)
    return [(float(p), bool(p >= config.UMBRAL_CRITICO), max(1, int(round(d)))) for p, d in zip(probs, dias)]


def clasificar_documento(texto):
    """Devuelve (clase, confianza). Texto vacio -> ('desconocido', 0)."""
    if not texto or not texto.strip():
        return "desconocido", 0.0
    clf = _cargar("documentos")
    proba = clf.predict_proba([texto[:50000]])[0]
    i = int(np.argmax(proba))
    return str(clf.classes_[i]), float(proba[i])


def documentos_faltantes(tipo, clases_detectadas):
    return [d for d in TIPOS[tipo]["docs"] if d not in set(clases_detectadas)]


def rankear_cvs(perfil, cvs):
    """Preseleccion por similitud de texto con el perfil. Solo ordena: la decision final es humana."""
    cvs = {k: v for k, v in cvs.items() if (v or "").strip()}
    if not cvs:
        return []
    nombres, textos = list(cvs), list(cvs.values())
    perfil = (perfil or "").strip() or " ".join(textos)
    try:
        vec = TfidfVectorizer(sublinear_tf=True).fit([perfil] + textos)
        sims = cosine_similarity(vec.transform([perfil]), vec.transform(textos))[0]
    except ValueError:
        return [(n, 0.0) for n in cvs]
    orden = np.argsort(-sims)
    return [(nombres[i], float(sims[i])) for i in orden]

"""Decisions: fast, typed answers about a piece of text, and small models that take over repetitive ones.

Two ideas from 2026, put to work for an analyst (ledger D-030):

  Typed decisions ("System One" models such as TypeSafe's Jev and its open local counterparts). Instead of asking
  a language model to write about a text, ask it a closed question (yes/no, one of N labels, a level on a scale)
  and read the probability of each answer from a single forward pass. Here the model that is already loaded does
  it: one token per question, about 0.2 s, no text generated, nothing new on the GPU. The question format is the
  `/v1/systemone` wire format, so a dedicated decision-model server (Ollaya, Ollama 0.40+, or the hosted Jev) can
  be used instead by setting its address in the Studio.

  Record, shadow, live (Pecca's method). When the same decision is made again and again (labelling complaints
  every morning, sizing each request), the answers the large model gave are a training set. A small CPU model is
  trained on them, run in shadow beside the large one, and promoted when it agrees often enough; from then on it
  answers in milliseconds and the large model is asked only when the small one is unsure.

  record   every answer the teacher gives is logged
  shadow   a trained model answers too; both answers are logged, the teacher's is used
  live     the trained model answers when its confidence clears the threshold chosen for the target precision;
           otherwise the teacher answers. A share of the model's answers is still checked against the teacher,
           and a drop in agreement sends the decision back to shadow.

Promotion is the user's call (an approval in the Studio); the gates only decide whether it may be offered.
"""
from __future__ import annotations

import hashlib
import json
import math
import random
import re
import threading
import time
from pathlib import Path

from . import config, llm
from .approvals import approvals
from .commands import Arg, command, fail, ok, rows_table
from .engine import EngineError, engine

GATES = {"min_examples": 150, "min_shadow": 40, "min_agreement": 0.90, "target_precision": 0.95}
AUDIT_RATE = 0.06                  # share of the live model's answers that are still checked against the teacher
BATCH_SECONDS = 240                # one `da decide --table` call works at most this long, then says how to go on
_lock = threading.RLock()
_models: dict[str, tuple[float, object]] = {}


class DecisionError(ValueError):
    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


# ====================================================================== questions
def make_question(kind: str, instructions: str, options: list[str] | None = None, descriptions: dict | None = None) -> dict:
    """A question in the systemone wire shape. kind: 'noul' (yes/no), 'choice' (labels), 'score' (ordered levels)."""
    instructions = " ".join((instructions or "").split())
    if not instructions:
        raise DecisionError("a decision needs a question")
    if kind == "noul":
        return {"type": "noul", "instructions": instructions}
    opts = [o.strip() for o in options or [] if o and o.strip()]
    if kind == "choice":
        if not 2 <= len(opts) <= len(llm.LETTERS):
            raise DecisionError(f"a choice needs 2 to {len(llm.LETTERS)} options", 'for example: --options "Loans | Cards | Fees"')
        if len(set(o.lower() for o in opts)) != len(opts):
            raise DecisionError("the options must be different from each other")
        return {"type": "choice", "instructions": instructions, "criteria": {o: (descriptions or {}).get(o) for o in opts}}
    if kind == "score":
        if not 2 <= len(opts) <= 10:
            raise DecisionError("a score needs 2 to 10 levels, lowest first", 'for example: --levels "calm | annoyed | angry"')
        return {"type": "score", "instructions": instructions, "criteria": opts}
    raise DecisionError("the type is noul, choice or score")


def _labels(q: dict) -> list[str]:
    if q["type"] == "noul":
        return ["yes", "no"]
    return list(q["criteria"]) if q["type"] == "choice" else [str(x) for x in q["criteria"]]


def _answer(q: dict, probs: list[float]) -> dict:
    """Probabilities over the labels -> the answer in the wire shape, plus `label` and `confidence` for convenience."""
    labels = _labels(q)
    best = max(range(len(probs)), key=lambda i: probs[i])
    dist = {lab: round(p, 4) for lab, p in zip(labels, probs)}
    if q["type"] == "noul":
        return {"type": "noul", "noul": round(probs[0], 4), "label": "yes" if probs[0] >= 0.5 else "no",
                "confidence": round(max(probs[0], 1 - probs[0]), 4), "probabilities": dist}
    if q["type"] == "score":
        expected = sum(i * p for i, p in enumerate(probs))
        return {"type": "score", "score": round(expected, 4), "label": labels[best], "confidence": round(probs[best], 4),
                "legend": {str(i): lab for i, lab in enumerate(labels)}, "probabilities": dist}
    return {"type": "choice", "choice": labels[best], "label": labels[best], "confidence": round(probs[best], 4), "probabilities": dist}


# ====================================================================== teachers
SYSTEM = "You answer one closed question about the given text with a single letter and nothing else."


def _prompt(state: str, q: dict) -> tuple[str, int]:
    labels = _labels(q)
    lines = []
    for letter, lab in zip(llm.LETTERS, labels):
        desc = (q.get("criteria") or {}).get(lab) if q["type"] == "choice" else None
        lines.append(f"{letter}. {lab}" + (f": {desc}" if desc else ""))
    scale = " (the options are ordered from lowest to highest)" if q["type"] == "score" else ""
    return (f"TEXT:\n{state.strip()[:6000]}\n\nQUESTION: {q['instructions']}{scale}\n" + "\n".join(lines) +
            "\n\nAnswer with the letter only."), len(labels)


def ask_builtin(state: str, questions: dict) -> dict:
    """Each question is one forward pass of the loaded model; the answer is read from the first token."""
    out = {}
    for qid, q in questions.items():
        prompt, n = _prompt(state, q)
        r = llm.choose(SYSTEM, prompt, n)
        if r["mass"] < 0.2:
            raise DecisionError("the model did not answer with one of the options", "rephrase the question so that exactly one option applies")
        out[qid] = _answer(q, r["probs"])
    return out


def ask_endpoint(state: str, questions: dict) -> dict:
    """A dedicated decision model behind the systemone wire format (Ollaya, Ollama 0.40+, Jev)."""
    import httpx
    s = config.settings()
    base = str(s.get("decision_endpoint") or "").rstrip("/")
    body = {"model": s.get("decision_model") or "laya", "state": state[:20000],
            "questions": {qid: {k: v for k, v in q.items() if v is not None} for qid, q in questions.items()}}
    try:
        r = httpx.post(base + "/v1/systemone", json=body, timeout=60, headers={"Authorization": "Bearer local"})
    except httpx.HTTPError as e:
        raise DecisionError(f"the decision server at {base} did not answer ({type(e).__name__})",
                            "clear the decision server address in the Studio's settings to use the loaded model instead") from None
    if r.status_code != 200:
        raise DecisionError(f"the decision server answered HTTP {r.status_code}: {r.text[:200]}")
    out = {}
    for qid, a in (r.json().get("answers") or {}).items():
        q = questions.get(qid)
        if q is None:
            continue
        labels = _labels(q)
        if a.get("type") == "noul":
            p = float(a.get("noul") or 0)
            out[qid] = _answer(q, [p, 1 - p])
        else:
            dist = a.get("probabilities") or {}
            probs = [float(dist.get(lab, dist.get(str(i), 0))) for i, lab in enumerate(labels)]
            total = sum(probs) or 1
            out[qid] = _answer(q, [p / total for p in probs])
    return out


def teacher_name() -> str:
    s = config.settings()
    return f"endpoint:{s.get('decision_model') or 'laya'}" if s.get("decision_endpoint") else "loaded model"


def ask(state: str, questions: dict) -> dict:
    return ask_endpoint(state, questions) if config.settings().get("decision_endpoint") else ask_builtin(state, questions)


# ====================================================================== named decisions
NAME = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


def _dir(name: str) -> Path:
    return config.STATE / "decisions" / name


def load(name: str) -> dict | None:
    try:
        return json.loads((_dir(name) / "decision.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def save(d: dict) -> None:
    folder = _dir(d["name"])
    folder.mkdir(parents=True, exist_ok=True)
    tmp = folder / "decision.json.tmp"
    tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8")
    tmp.replace(folder / "decision.json")


def names() -> list[str]:
    root = config.STATE / "decisions"
    return sorted(p.name for p in root.iterdir() if (p / "decision.json").exists()) if root.exists() else []


def define(name: str, q: dict) -> dict:
    if not NAME.match(name or ""):
        raise DecisionError("a decision's name is lower-case letters, digits and underscores", "for example: complaint_category")
    with _lock:
        d = load(name)
        if d is not None:
            if d["question"] != q:
                raise DecisionError(f"'{name}' already exists with a different question or options",
                                    f"use another name, or the same question: {d['question']['instructions']} [{' | '.join(_labels(d['question']))}]")
            return d
        d = {"name": name, "question": q, "mode": "record", "teacher": teacher_name(), "created_at": time.time(),
             "gates": dict(GATES), "model": None, "counts": {"teacher": 0, "model": 0, "shadow_n": 0, "shadow_agree": 0,
                                                             "audit_n": 0, "audit_agree": 0}}
        save(d)
        return d


def _key(text: str) -> str:
    return hashlib.sha1(" ".join(text.split()).lower().encode()).hexdigest()[:20]


def _log(name: str, rec: dict) -> None:
    with _lock, open(_dir(name) / "log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def records(name: str) -> list[dict]:
    try:
        with open(_dir(name) / "log.jsonl", encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]
    except OSError:
        return []


def examples(name: str) -> dict[str, dict]:
    """The teacher's answers, one per distinct text (the latest wins): the training set."""
    out: dict[str, dict] = {}
    for r in records(name):
        if r.get("teacher"):
            out[r["key"]] = r
    return out


def _model(name: str, d: dict):
    info = d.get("model")
    if not info:
        return None
    with _lock:
        cached = _models.get(name)
        if cached and cached[0] == info["trained_at"]:
            return cached[1]
        import joblib
        try:
            m = joblib.load(_dir(name) / "model.joblib")
        except Exception:
            return None
        _models[name] = (info["trained_at"], m)
        return m


def _predict(model, text: str) -> tuple[str, float]:
    probs = model.predict_proba([text])[0]
    i = int(probs.argmax())
    return str(model.classes_[i]), float(probs[i])


def decide(name: str, text: str) -> dict:
    """One decision through a named decision's current mode. Returns the answer with `by` ('model' or 'teacher')."""
    d = load(name)
    if d is None:
        raise DecisionError(f"there is no decision named '{name}'")
    q, key = d["question"], _key(text)
    model = _model(name, d) if d["mode"] in ("shadow", "live") else None
    guess = _predict(model, text) if model is not None else None
    threshold = (d.get("model") or {}).get("threshold", 1.0)
    use_model = d["mode"] == "live" and guess is not None and guess[1] >= threshold
    audit = use_model and random.random() < AUDIT_RATE
    rec = {"t": time.time(), "key": key, "text": text[:2000]}
    with _lock:
        d = load(name)
        c = d["counts"]
        if use_model and not audit:
            c["model"] += 1
            save(d)
            labels = _labels(q)
            probs = [guess[1] if lab == guess[0] else (1 - guess[1]) / max(1, len(labels) - 1) for lab in labels]
            ans = _answer(q, probs)
            _log(name, {**rec, "model": guess[0], "confidence": round(guess[1], 4)})
            return {**ans, "by": "model"}
    ans = ask(text, {"q": q})["q"]
    with _lock:
        d = load(name)
        c = d["counts"]
        c["teacher"] += 1
        rec.update(teacher=ans["label"], teacher_confidence=ans["confidence"])
        if guess is not None:
            rec.update(model=guess[0], confidence=round(guess[1], 4))
            agree = guess[0] == ans["label"]
            if audit:
                c["audit_n"] += 1
                c["audit_agree"] += int(agree)
            elif guess[1] >= threshold:                      # shadow counts only what the model would have answered itself
                c["shadow_n"] += 1
                c["shadow_agree"] += int(agree)
        # a live model that stops agreeing with its teacher goes back to shadow
        if d["mode"] == "live" and c["audit_n"] >= 30 and c["audit_agree"] / c["audit_n"] < d["gates"]["min_agreement"] - 0.05:
            d["mode"], d["demoted"] = "shadow", {"at": time.time(), "why": f"agreement with the teacher fell to {c['audit_agree'] / c['audit_n']:.0%}"}
        save(d)
        _log(name, rec)
    return {**ans, "by": "teacher"}


# ====================================================================== training (the small model)
def train(name: str) -> dict:
    """Train candidates on the teacher's answers, pick the best by cross-validation, choose the confidence
    threshold for the target precision, save the model and an audit report. The decision moves to 'shadow'."""
    import joblib
    import numpy as np
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import confusion_matrix, f1_score
    from sklearn.model_selection import StratifiedKFold, cross_val_predict
    from sklearn.pipeline import FeatureUnion, make_pipeline

    d = load(name)
    if d is None:
        raise DecisionError(f"there is no decision named '{name}'")
    ex = list(examples(name).values())
    gates = d["gates"]
    if len(ex) < gates["min_examples"]:
        raise DecisionError(f"'{name}' has {len(ex)} recorded answers; training needs at least {gates['min_examples']}",
                            "keep deciding with it (da decide … --name …); every answer is recorded")
    texts, y = [e["text"] for e in ex], np.array([e["teacher"] for e in ex])
    labels, counts = np.unique(y, return_counts=True)
    if len(labels) < 2:
        raise DecisionError(f"every recorded answer is '{labels[0]}': there is nothing to learn yet")
    folds = int(min(5, counts.min()))
    if folds < 2:
        rare = labels[counts.argmin()]
        raise DecisionError(f"the answer '{rare}' was recorded only once; each answer needs at least two examples",
                            "record more examples, or merge rare options")
    candidates = {
        "tfidf_words": make_pipeline(TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True, min_df=1),
                                     LogisticRegression(max_iter=2000, C=8.0, class_weight="balanced")),
        "tfidf_chars": make_pipeline(TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True),
                                     LogisticRegression(max_iter=2000, C=8.0, class_weight="balanced")),
        "tfidf_both": make_pipeline(FeatureUnion([("w", TfidfVectorizer(ngram_range=(1, 2), sublinear_tf=True)),
                                                  ("c", TfidfVectorizer(analyzer="char_wb", ngram_range=(2, 5), sublinear_tf=True))]),
                                    LogisticRegression(max_iter=3000, C=8.0, class_weight="balanced")),
    }
    cv = StratifiedKFold(n_splits=folds, shuffle=True, random_state=7)
    board, best = [], None
    for cname, pipe in candidates.items():
        proba = cross_val_predict(pipe, texts, y, cv=cv, method="predict_proba")
        order = np.unique(y)
        pred = order[proba.argmax(axis=1)]
        acc, f1 = float((pred == y).mean()), float(f1_score(y, pred, average="macro"))
        board.append({"candidate": cname, "accuracy": round(acc, 4), "macro_f1": round(f1, 4)})
        if best is None or f1 > best[1]:
            best = (cname, f1, proba, pred, order)
    cname, _, proba, pred, order = best
    conf = proba.max(axis=1)
    correct = pred == y
    threshold, coverage, precision = 1.01, 0.0, 1.0
    for t in sorted(set(np.round(conf, 3))):                 # the lowest confidence that still meets the target precision
        mask = conf >= t
        if mask.sum() < max(10, 0.05 * len(y)):
            break
        p = float(correct[mask].mean())
        if p >= gates["target_precision"]:
            threshold, coverage, precision = float(t), float(mask.mean()), p
            break
    model = candidates[cname].fit(texts, y)
    folder = _dir(name)
    joblib.dump(model, folder / "model.joblib")
    cm = confusion_matrix(y, pred, labels=order).tolist()
    info = {"trained_at": time.time(), "candidate": cname, "examples": len(ex), "folds": folds, "board": board,
            "cv_accuracy": round(float(correct.mean()), 4), "threshold": round(threshold, 3), "coverage": round(coverage, 4),
            "precision_at_threshold": round(precision, 4), "labels": [str(x) for x in order], "confusion": cm,
            "class_counts": {str(k): int(v) for k, v in zip(labels, counts)}}
    with _lock:
        d = load(name)
        d["model"] = info
        d["mode"] = "shadow"
        d["counts"].update(shadow_n=0, shadow_agree=0, audit_n=0, audit_agree=0)
        d.pop("demoted", None)
        save(d)
        _models.pop(name, None)
    (folder / "report.md").write_text(_report(d), encoding="utf-8")
    return info


def _report(d: dict) -> str:
    m, q = d["model"], d["question"]
    lines = [f"# Decision `{d['name']}`: audit report", "",
             f"Question: {q['instructions']}  ", f"Answers: {' | '.join(_labels(q))}  ",
             f"Teacher: {d['teacher']}  ", f"Trained: {time.strftime('%Y-%m-%d %H:%M', time.localtime(m['trained_at']))} on "
             f"{m['examples']} distinct texts the teacher answered  ", "",
             "## Candidates (identical cross-validation folds)", "", "| Candidate | Accuracy | Macro F1 |", "|---|---|---|"]
    lines += [f"| {b['candidate']}{' (chosen)' if b['candidate'] == m['candidate'] else ''} | {b['accuracy']:.1%} | {b['macro_f1']:.3f} |" for b in m["board"]]
    lines += ["", "## Threshold", "",
              (f"The model answers by itself only when its confidence is at least **{m['threshold']:.3f}**: on held-out folds that "
               f"covers {m['coverage']:.0%} of texts with {m['precision_at_threshold']:.1%} agreement with the teacher "
               f"(target {d['gates']['target_precision']:.0%}). Below it the teacher answers.") if m["threshold"] <= 1 else
              f"No confidence level reached the target of {d['gates']['target_precision']:.0%} agreement: the model cannot go live yet.",
              "", "## Confusion on held-out folds (rows: teacher, columns: model)", "",
              "| | " + " | ".join(m["labels"]) + " |", "|---|" + "---|" * len(m["labels"])]
    lines += [f"| **{lab}** | " + " | ".join(str(v) for v in row) + " |" for lab, row in zip(m["labels"], m["confusion"])]
    lines += ["", "## Examples per answer", ""] + [f"- {k}: {v}" for k, v in m["class_counts"].items()]
    lines += ["", "## Gates for going live", "",
              f"- at least {d['gates']['min_shadow']} shadow decisions above the threshold, with at least {d['gates']['min_agreement']:.0%} agreement",
              "- the user's approval in the Studio",
              f"- once live, {AUDIT_RATE:.0%} of the model's answers are still checked; agreement below "
              f"{d['gates']['min_agreement'] - 0.05:.0%} over 30 checks sends it back to shadow", ""]
    return "\n".join(lines)


def status(name: str) -> dict:
    d = load(name)
    if d is None:
        raise DecisionError(f"there is no decision named '{name}'")
    c, g, m = d["counts"], d["gates"], d.get("model")
    n_ex = len(examples(name))
    shadow_rate = c["shadow_agree"] / c["shadow_n"] if c["shadow_n"] else None
    blockers = []
    if m is None:
        blockers.append(f"not trained yet ({n_ex} of {g['min_examples']} recorded answers)")
    else:
        if m["threshold"] > 1:
            blockers.append("no confidence level met the target precision in training")
        if c["shadow_n"] < g["min_shadow"]:
            blockers.append(f"{c['shadow_n']} of {g['min_shadow']} shadow decisions")
        elif shadow_rate is not None and shadow_rate < g["min_agreement"]:
            blockers.append(f"shadow agreement {shadow_rate:.0%} is below {g['min_agreement']:.0%}")
    return {"decision": d, "examples": n_ex, "shadow_agreement": shadow_rate, "blockers": blockers,
            "ready": d["mode"] == "shadow" and not blockers}


def promote(name: str) -> dict:
    s = status(name)
    d = s["decision"]
    if d["mode"] == "live":
        return d
    if not s["ready"]:
        raise DecisionError(f"'{name}' cannot go live yet: " + "; ".join(s["blockers"] or [f"it is in {d['mode']} mode"]),
                            f"da decide status {name} shows where it stands")
    m = d["model"]
    approvals().require("decision_live", f"{name}:{m['trained_at']}",
                        f"Let a small model answer the decision “{name}” by itself",
                        f"Question: {d['question']['instructions']}\nTrained on {m['examples']} answers of the {d['teacher']}. In shadow it "
                        f"agreed on {s['shadow_agreement']:.0%} of {d['counts']['shadow_n']} decisions. It will answer when it is at "
                        f"least {m['threshold']:.0%} confident (about {m['coverage']:.0%} of cases); the rest still go to the "
                        f"{d['teacher']}. Report: state/decisions/{name}/report.md")
    with _lock:
        d = load(name)
        d["mode"], d["promoted_at"] = "live", time.time()
        save(d)
    return d


def demote(name: str, to: str = "shadow") -> dict:
    with _lock:
        d = load(name)
        if d is None:
            raise DecisionError(f"there is no decision named '{name}'")
        d["mode"] = to if to in ("record", "shadow") and (to == "record" or d.get("model")) else "record"
        save(d)
        return d


# ====================================================================== sizing a request (used by the runtime)
SIZE_Q = make_question("choice", "How much work is this request to a data analyst's assistant?", ["quick", "analysis", "build"],
                  {"quick": "a question that needs no data or one or two lookups",
                   "analysis": "needs several queries, comparison, explanation or a model",
                   "build": "asks for something to be made: a dashboard, a report, a deck, a schedule"})


def size_request(text: str) -> dict | None:
    """'quick' | 'analysis' | 'build' for a user's message, with its confidence; None when it cannot be told.
    A decision the system makes for every single request, which is exactly what record → shadow → live is for."""
    try:
        define("request_size", SIZE_Q)
        r = decide("request_size", text[:3000])
        return {"size": r["label"], "confidence": r["confidence"], "by": r["by"]}
    except Exception as e:
        print(f"[decisions] request sizing skipped: {type(e).__name__}: {e}", flush=True)
        return None


# ====================================================================== commands
def _split(options: str | None) -> list[str]:
    return [o.strip() for o in re.split(r"\s*\|\s*", options or "") if o.strip()]


def _show(ans: dict) -> str:
    dist = ", ".join(f"{k} {v:.0%}" for k, v in sorted(ans["probabilities"].items(), key=lambda x: -x[1])[:6])
    extra = f" (score {ans['score']:.2f})" if ans["type"] == "score" else ""
    return f"{ans['label']}{extra} · confidence {ans['confidence']:.0%} · {dist}"


@command("decide", "A fast, typed decision about a text: yes/no, one of several labels, or a level on a scale, with a "
                   "probability for each answer. For one text, or for every row of a table (labelling, triage, routing). "
                   "A named decision is recorded and can later be handed to a small model.",
         [Arg("question", "the question to answer about each text"),
          Arg("--options", "labels to choose from, separated by ' | ' (a choice)", required=False),
          Arg("--levels", "ordered levels, lowest first, separated by ' | ' (a score)", required=False),
          Arg("--text", "the text to decide about", required=False),
          Arg("--table", "decide for every row of this table", required=False),
          Arg("--column", "the text column of that table", required=False),
          Arg("--id", "a column that identifies the rows (kept in the result)", required=False, dest="id_col"),
          Arg("--as", "name of the result table in the cache (default: <name>_decided)", required=False, dest="as_name"),
          Arg("--name", "a name for this decision, so that its answers are recorded and it can be trained", required=False),
          Arg("--limit", "rows to decide in this call (default 400; decided rows are skipped next time)", "int", False, 400, "limit")],
         group="Decide", stdin="text",
         examples=['da decide "Is the customer threatening to leave?" --text "Refund me today or I close my account"',
                   'da decide "What is the complaint about?" --options "ATM | Cards | Fees | Loans | Mobile App | Service" --table crm.crm.complaints --column body --id complaint_id --name complaint_topic',
                   'da decide "How urgent is this?" --levels "can wait | soon | now" --text "Card swallowed by the ATM, I am travelling tomorrow"'])
def cmd_decide(question: str, options: str | None = None, levels: str | None = None, text: str | None = None, table: str | None = None,
               column: str | None = None, id_col: str | None = None, as_name: str | None = None, name: str | None = None, limit: int = 400) -> dict:
    kind = "choice" if options else ("score" if levels else "noul")
    try:
        q = make_question(kind, question, _split(options or levels))
    except DecisionError as e:
        return fail(str(e), e.hint)
    try:
        if not table:
            if not text or not text.strip():
                return fail("give the text to decide about (--text), or a table and its text column (--table, --column)")
            if name:
                define(name, q)
                ans = decide(name, text)
            else:
                ans = {**ask(text, {"q": q})["q"], "by": "teacher"}
            return ok(_show(ans), notes=[f"answered by the {'small model' if ans['by'] == 'model' else teacher_name()}"])
        if not column:
            return fail("which column holds the text? --column <name>", f"da know {table} shows the columns")
        if not name:
            return fail("a table needs a named decision (--name), so that progress is kept and repeated runs are cheap",
                        'add for example: --name complaint_topic')
        d = define(name, q)
        eng = engine()
        idc = f'"{id_col}"' if id_col else "row_number() OVER ()"
        src, _ = eng.run(f'SELECT {idc} AS id, "{column}"::VARCHAR AS text FROM {table}')
        if src is None or src.num_rows == 0:
            return fail(f"{table} has no rows")
        ids, texts = src.column("id").to_pylist(), src.column("text").to_pylist()
        known = {r["key"]: r for r in records(name)}
        t0, done_now, rows_out = time.time(), 0, []
        stopped = None
        for rid, tx in zip(ids, texts):
            if tx is None or not str(tx).strip():
                rows_out.append((rid, tx, None, None, None))
                continue
            k = _key(str(tx))
            prev = known.get(k)
            if prev is not None:                              # decided before: free
                rows_out.append((rid, tx, prev.get("teacher") or prev.get("model"), prev.get("teacher_confidence") or prev.get("confidence"),
                                 "teacher" if prev.get("teacher") else "model"))
                continue
            if done_now >= max(1, min(int(limit), 5000)):
                stopped = "the row limit of this call"
                break
            if time.time() - t0 > BATCH_SECONDS:
                stopped = f"{BATCH_SECONDS} seconds of work"
                break
            ans = decide(name, str(tx))
            known[k] = {"teacher" if ans["by"] == "teacher" else "model": ans["label"]}
            rows_out.append((rid, tx, ans["label"], ans["confidence"], ans["by"]))
            done_now += 1
        import pyarrow as pa
        out = pa.table({"id": [r[0] for r in rows_out], "text": [r[1] for r in rows_out], "answer": [r[2] for r in rows_out],
                        "confidence": [r[3] for r in rows_out], "decided_by": [r[4] for r in rows_out]})
        target = (as_name or f"{name}_decided").lower().removeprefix("cache.")
        eng.store_table(target, out, source=None, kind="derived", query=f"da decide {name} on {table}.{column}")
        dist: dict[str, int] = {}
        for r in rows_out:
            if r[2] is not None:
                dist[r[2]] = dist.get(r[2], 0) + 1
        by_model = sum(1 for r in rows_out if r[4] == "model")
        remaining = len(ids) - len(rows_out)
        unsure = sum(1 for r in rows_out if r[3] is not None and r[3] < 0.6)
        notes = [f"{done_now} decided now in {time.time() - t0:.0f} s, {len(rows_out) - done_now} known from before"
                 + (f", {by_model} by the small model" if by_model else "")]
        if unsure:
            notes.append(f"{unsure} answer(s) with confidence under 60%: look at those rows before relying on them")
        if stopped:
            notes.append(f"stopped at {stopped}: {remaining} row(s) left. Run the same command again to continue")
        st = status(name)
        if st["decision"]["mode"] == "record" and st["examples"] >= st["decision"]["gates"]["min_examples"]:
            notes.append(f"{st['examples']} answers are recorded: da decide train {name} would train a small model on them")
        return ok(f"{len(rows_out)} of {len(ids)} row(s) decided", table=rows_table(["answer", "rows"], sorted(dist.items(), key=lambda x: -x[1])),
                  saved_table=f"cache.{target}", notes=notes, hint=f'join it back: SELECT … FROM {table} t JOIN cache.{target} d ON d.id = t.{id_col or "<key>"}')
    except DecisionError as e:
        return fail(str(e), e.hint)
    except (llm.LlmUnavailable, EngineError) as e:
        return fail(str(e), getattr(e, "hint", None))


@command("decide status", "Where a named decision stands: its mode (record, shadow, live), how many answers are recorded, "
                          "how well the small model agrees, what is missing before it can go live. Without a name: all decisions.",
         [Arg("name", "the decision's name", required=False)], group="Decide")
def cmd_decide_status(name: str | None = None) -> dict:
    if not name:
        rows = []
        for n in names():
            s = status(n)
            d = s["decision"]
            rows.append([n, d["mode"], s["examples"], d["counts"]["teacher"], d["counts"]["model"],
                         f"{s['shadow_agreement']:.0%}" if s["shadow_agreement"] is not None else "", d["question"]["instructions"][:60]])
        if not rows:
            return ok("no named decisions yet", hint="da decide … --name <name> starts one")
        return ok(f"{len(rows)} decision(s)", table=rows_table(["name", "mode", "recorded", "by teacher", "by model", "shadow agreement", "question"], rows))
    try:
        s = status(name)
    except DecisionError as e:
        return fail(str(e), e.hint)
    d, m, c = s["decision"], s["decision"].get("model"), s["decision"]["counts"]
    lines = [f"question: {d['question']['instructions']}", f"answers: {' | '.join(_labels(d['question']))}",
             f"mode: {d['mode']}   teacher: {d['teacher']}", f"recorded answers (distinct texts): {s['examples']}",
             f"answered by the teacher: {c['teacher']}   by the small model: {c['model']}"]
    if m:
        lines += [f"model: {m['candidate']}, trained on {m['examples']} texts, {m['cv_accuracy']:.1%} agreement in cross-validation",
                  f"answers alone at confidence ≥ {m['threshold']:.2f}: covers {m['coverage']:.0%} with {m['precision_at_threshold']:.1%} agreement"
                  if m["threshold"] <= 1 else "no confidence level met the target precision",
                  f"shadow: {c['shadow_agree']} of {c['shadow_n']} agreed" + (f" ({s['shadow_agreement']:.0%})" if s["shadow_agreement"] is not None else "")]
        if c["audit_n"]:
            lines.append(f"live checks: {c['audit_agree']} of {c['audit_n']} agreed")
    if d.get("demoted"):
        lines.append(f"sent back to shadow: {d['demoted']['why']}")
    if s["blockers"]:
        lines.append("before it can go live: " + "; ".join(s["blockers"]))
    elif d["mode"] == "shadow":
        lines.append(f"ready to go live: da decide promote {name} (the user approves it)")
    return ok(f"{name}: {d['mode']}", text="\n".join(lines))


@command("decide train", "Train a small CPU model on the recorded answers of a named decision and start running it in shadow.",
         [Arg("name", "the decision's name")], group="Decide")
def cmd_decide_train(name: str) -> dict:
    try:
        m = train(name)
    except DecisionError as e:
        return fail(str(e), e.hint)
    line = (f"answers alone at confidence ≥ {m['threshold']:.2f}: covers {m['coverage']:.0%} of cases with {m['precision_at_threshold']:.1%} agreement"
            if m["threshold"] <= 1 else "no confidence level met the target precision: it stays in shadow and needs more examples")
    return ok(f"trained {m['candidate']} on {m['examples']} texts: {m['cv_accuracy']:.1%} agreement with the teacher in cross-validation",
              table=rows_table(["candidate", "accuracy", "macro F1"], [[b["candidate"], f"{b['accuracy']:.1%}", b["macro_f1"]] for b in m["board"]]),
              notes=[line, "now in shadow: the teacher still answers, and the model's answers are compared with it"],
              hint=f"da decide status {name}; the audit report is in the Studio under Decisions")


@command("decide promote", "Ask the user to let the small model answer a named decision by itself (the gates must be met).",
         [Arg("name", "the decision's name")], group="Decide")
def cmd_decide_promote(name: str) -> dict:
    try:
        d = promote(name)
    except DecisionError as e:
        return fail(str(e), e.hint)
    return ok(f"{name} is live: the small model answers when it is at least {d['model']['threshold']:.0%} confident, the "
              f"{d['teacher']} answers the rest")


@command("decide demote", "Take a named decision back to shadow (the teacher answers everything again).",
         [Arg("name", "the decision's name")], group="Decide")
def cmd_decide_demote(name: str) -> dict:
    try:
        d = demote(name)
    except DecisionError as e:
        return fail(str(e), e.hint)
    return ok(f"{name} is in {d['mode']} mode")

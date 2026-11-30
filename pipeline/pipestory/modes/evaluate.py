"""Scoring of mode pages against a labelled simulated day (story-eval, tests):
portfolio precision/recall and learner topic precision/recall."""

from __future__ import annotations


def _match_pf(c: dict, label: dict) -> bool:
    k, key = label["kind"], label["key"].lower()
    if k == "note":
        return c["kind"] == "note" and key in (c.get("text") or "").lower()
    if k == "shipped":
        return (c.get("project") or "").lower() == key and (c["kind"] == "shipped" or bool({"push", "deploy"} & set(c.get("signals") or [])))
    if k == "new_file":
        return c["kind"] == "new_file" and (c.get("file") or "").lower() == key
    return c["kind"] == k and (c.get("project") or "").lower() == key


def portfolio(entries: list[dict], labels: dict) -> dict:
    truth = labels.get("portfolio", [])
    noise = [n.lower() for n in labels.get("portfolio_noise", [])]
    tp = [c for c in entries if any(_match_pf(c, lb) for lb in truth)]
    fp = [c for c in entries if c not in tp]
    found = [lb for lb in truth if any(_match_pf(c, lb) for c in entries)]
    return {
        "candidates": len(entries), "true_positives": len(tp), "false_positives": len(fp),
        "precision": round(len(tp) / len(entries), 3) if entries else None,
        "recall": round(len(found) / len(truth), 3) if truth else None,
        "noise_hits": [c.get("project") or c.get("file") for c in fp if (c.get("project") or c.get("file") or "").lower() in noise],
    }


def learner(topics: list[dict], labels: dict) -> dict:
    truth = [x.lower() for x in labels.get("learner", [])]
    noise = [x.lower() for x in labels.get("learner_noise", [])]
    hit = lambda x, t: t in x["topic"].lower()  # noqa: E731
    tp = [x for x in topics if any(hit(x, t) for t in truth)]
    found = [t for t in truth if any(hit(x, t) for x in topics)]
    return {
        "topics": len(topics), "true_positives": len(tp),
        "precision": round(len(tp) / len(topics), 3) if topics else None,
        "recall": round(len(found) / len(truth), 3) if truth else None,
        "noise_hits": [x["topic"] for x in topics if any(n in x["topic"].lower() for n in noise)],
    }

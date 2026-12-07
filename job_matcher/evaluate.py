"""`python -m job_matcher eval`: how well does scoring separate jobs you pursued from jobs you dismissed?

Uses jobs_cache.json as labels (interested/applied = 1, dismissed = 0). The cache stores titles only, so this
measures the *title-level* signal; real runs also see descriptions and should do at least as well.
"""
import numpy as np

from .cache import load_cache
from .config import Paths, load_config, load_experience
from .embeddings import build_embedder
from .scoring import (auc, chunk_experience, dedupe_chunks, feedback_raw, labelled_examples, percentile_rank,
                      semantic_raw, title_score, title_text)


def run_eval(paths=None, cfg=None, embedder=None, out=print):
    paths = paths or Paths()
    cfg = cfg or load_config(paths.config)
    cache = load_cache(paths.cache)
    ex = labelled_examples(cache)
    y = np.array([1 if l == 1 else 0 for _, _, l in ex])
    n_pos, n_neg = int(y.sum()), int((1 - y).sum())
    out("Labelled jobs: %d interested/applied, %d dismissed (junk titles excluded)" % (n_pos, n_neg))
    if n_pos < 3 or n_neg < 3:
        out("Not enough labelled jobs yet to evaluate.")
        return None

    embedder = embedder or build_embedder(cfg)
    chunks = chunk_experience(load_experience(paths))
    chunks, chunk_vecs = dedupe_chunks(chunks, embedder.embed(chunks))
    vecs = embedder.embed([t for _, t, _ in ex])
    ids = [i for i, _, _ in ex]
    titles = [cache[i]["title"] for i in ids]

    sem = percentile_rank(semantic_raw(vecs, chunk_vecs, cfg["semantic"]["top_k"]))
    ttl = np.array([title_score(t, cfg["titles"]) for t in titles])
    fcfg = cfg["feedback"]
    fb_raw, active = feedback_raw(ids, vecs, ids, vecs, [l for _, _, l in ex], fcfg["k"], 1, 1)
    fb = percentile_rank(fb_raw) if active else np.full(len(ids), 0.5)
    w = cfg["weights"]
    combined = (w["semantic"] * sem + w["title"] * ttl + w["feedback"] * fb) / (w["semantic"] + w["title"] + w["feedback"])

    out("Embedder: %s | experience entries: %d" % (getattr(embedder, "name", "?"), len(chunks)))
    out("")
    out("%-34s %s" % ("component", "AUC (0.5 = coin flip, 1.0 = perfect)"))
    for name, s in [("semantic (experience match)", sem), ("title boost/avoid", ttl),
                    ("feedback kNN (leave-one-out)", fb), ("combined (no location)", combined)]:
        out("%-34s %.3f" % (name, auc(s, y)))
    top = np.argsort(-combined)[:n_pos]
    out("")
    out("Precision@%d (positives among top %d by combined score): %.0f%%" % (n_pos, n_pos, 100 * y[top].mean()))
    out("Positives hit by an 'avoid' title term: %d of %d" % (int(((ttl == 0) & (y == 1)).sum()), n_pos))
    out("")
    out("Highest-scoring jobs you dismissed (candidates for new 'avoid' terms):")
    for i in [j for j in np.argsort(-combined) if y[j] == 0][:8]:
        out("  %.2f  %s  [%s]" % (combined[i], titles[i], cache[ids[i]].get("company", "")))
    out("Lowest-scoring jobs you pursued (candidates for new 'boost' terms):")
    for i in [j for j in np.argsort(combined) if y[j] == 1][:8]:
        out("  %.2f  %s  [%s]" % (combined[i], titles[i], cache[ids[i]].get("company", "")))
    return {"semantic": auc(sem, y), "title": auc(ttl, y), "feedback": auc(fb, y), "combined": auc(combined, y)}

"""Match scoring.

final = (w_sem * semantic + w_title * title_fit + w_fb * feedback) / sum(w)  x  location_factor

* semantic  - how close the posting is to the *best-matching entries* of your experience library
              (the library is split into one entry per accomplishment/skill line instead of being
              truncated to its first 1500 characters). Percentile-ranked within the day's batch so
              it is on the same 0-1 scale as the other parts whatever embedding model is used.
* title_fit - config-driven boost/avoid phrases, whole-word matches only ("lead" != "leadership").
* feedback  - kNN over jobs you marked interested/applied vs dismissed (leave-one-out, so a job never
              scores itself). Replaces v1's exact-title-substring matching and its company term, which
              was -1 for nearly every job (12 of 13 companies had at least one dismissal).
* location  - a multiplier, not a weight: a wrong-city posting can't be rescued by a good title.
"""
import re
import warnings

import numpy as np

from .cache import POSITIVE
from .textutil import is_plausible_title

# ---------------------------------------------------------------------------
# Experience library -> entries
# ---------------------------------------------------------------------------

_TAGS_RE = re.compile(r"`[^`]*`")
_LINK_RE = re.compile(r"\[([^\]]*)\]\([^)]*\)")


def _strip_md(text):
    text = _TAGS_RE.sub(" ", text)
    text = _LINK_RE.sub(r"\1", text)
    text = text.replace("**", "").replace("__", "")
    text = re.sub(r"(^|\s)[*_]+|[*_]+(\s|$)", " ", text)
    return re.sub(r"\s+", " ", text).strip(" -:\u2022")


def chunk_experience(markdown, min_len=40, max_len=900):
    """One entry per bullet / quoted summary / italic statement, prefixed with the role heading it sits under."""
    chunks, seen, heading = [], set(), ""
    for raw in (markdown or "").splitlines():
        line = raw.strip()
        if not line or set(line) <= {"-", "*", "_"}:
            continue
        if line.startswith("#"):
            level = len(line) - len(line.lstrip("#"))
            if level <= 2:
                heading = ""
            elif level <= 4:
                heading = re.sub(r"^(Role \d+:|Employer:|Angle [A-Z]:)\s*", "", _strip_md(line.lstrip("#")))
            continue
        body = line.lstrip(">").strip()
        if body.startswith(("- ", "* ")):
            body = body[2:]
        body = _strip_md(body)
        if len(body) < min_len or body.lower() in seen:
            continue
        seen.add(body.lower())
        chunks.append(((heading + ": ") if heading else "") + body[:max_len])
    return chunks


def dedupe_chunks(chunks, vecs, threshold=0.92):
    """Drop near-duplicate entries (the same accomplishment is often reworded for several resume angles)
    so top-k similarity measures breadth rather than counting one achievement three times."""
    keep = []
    for i in range(len(chunks)):
        if all(float(vecs[i] @ vecs[j]) < threshold for j in keep):
            keep.append(i)
    return [chunks[i] for i in keep], vecs[keep]


# ---------------------------------------------------------------------------
# Numeric helpers
# ---------------------------------------------------------------------------


def percentile_rank(values):
    """Rank / (n-1) in [0, 1], ties averaged. A single value maps to 0.5."""
    v = np.asarray(values, dtype=float)
    n = len(v)
    if n == 0:
        return v
    if n == 1:
        return np.array([0.5])
    order = v.argsort(kind="mergesort")
    ranks = np.empty(n)
    ranks[order] = np.arange(n)
    sv, i = v[order], 0
    while i < n:
        j = i
        while j + 1 < n and sv[j + 1] == sv[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + j) / 2.0
        i = j + 1
    return ranks / (n - 1)


def auc(scores, labels):
    """P(score of a random positive > score of a random negative); labels are 1 / 0."""
    s, y = np.asarray(scores, dtype=float), np.asarray(labels)
    n_pos, n_neg = int((y == 1).sum()), int((y == 0).sum())
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    ranks = percentile_rank(s) * (len(s) - 1) + 1  # 1-based, ties averaged
    return float((ranks[y == 1].sum() - n_pos * (n_pos + 1) / 2) / (n_pos * n_neg))


# ---------------------------------------------------------------------------
# Components
# ---------------------------------------------------------------------------


def has_term(text, term):
    """Whole-word / whole-phrase match, case-insensitive."""
    return bool(re.search(r"(?<![a-z0-9])" + re.escape(term.lower()) + r"(?![a-z0-9])", (text or "").lower()))


def title_score(title, tcfg):
    boost = any(has_term(title, t) for t in tcfg.get("boost", []))
    avoid = any(has_term(title, t) for t in tcfg.get("avoid", []))
    if boost and not avoid:
        return 1.0
    if avoid and not boost:
        return 0.0
    return 0.5


_REMOTE_TERMS = {"remote", "work from home", "telecommute", "distributed", "anywhere"}
_N_LOCATIONS_RE = re.compile(r"^\s*\d+\s+locations?\s*$", re.IGNORECASE)


def classify_location(text, structured, lcfg):
    """-> 'match' | 'weak' | 'unknown' | 'mismatch'.

    A *non*-match only counts as a mismatch when we can trust the text: it came from a dedicated field
    (structured), or it names a place you listed under location.reject. Text scraped from around a link
    is noisy, so it can raise a posting's standing but rarely lower it.
    """
    t = (text or "").strip()
    if not t:
        return "unknown"
    matched = [m for m in lcfg["match"] if has_term(t, m)]
    if matched:
        only_remote = all(m in _REMOTE_TERMS for m in matched)
        if only_remote and any(has_term(t, r) for r in lcfg["remote_excluded_regions"]) \
                and not any(has_term(t, w) for w in lcfg["weak"]):
            return "mismatch"  # "Remote - United States" doesn't help a Canada-based search
        return "match"
    if any(has_term(t, r) for r in lcfg["reject"]):
        return "mismatch"
    if any(has_term(t, w) for w in lcfg["weak"]):
        return "weak"
    if structured and re.search(r"[a-z]{3,}", t.lower()) and not _N_LOCATIONS_RE.match(t):
        return "mismatch"
    return "unknown"


def job_location_class(job, lcfg):
    """Location class for a job dict. The title is consulted too, because many boards put the place only
    there ('Project Manager - Toronto'): a title naming your place wins; a title naming a rejected place
    wins unless a structured location field already confirmed a match."""
    structured = job.get("location_structured", False)
    loc = classify_location(job.get("location_text", ""), structured, lcfg)
    from_title = classify_location(job.get("title", ""), False, lcfg)
    if from_title == "match":
        return "match"
    if from_title == "mismatch" and not (structured and loc == "match"):
        return "mismatch"
    return loc


def title_text(title, company):
    return (title or "").strip() + " at " + (company or "").strip()


def job_text(job):
    text = title_text(job["title"], job["company"])
    if job.get("description"):
        text += ". " + job["description"]
    return text


def semantic_raw(job_vecs, chunk_vecs, top_k):
    sims = job_vecs @ chunk_vecs.T
    k = max(1, min(int(top_k), sims.shape[1]))
    return np.sort(sims, axis=1)[:, -k:].mean(axis=1)


def labelled_examples(cache):
    """[(job_id, 'title at company', +1 | -1)] from your interested/applied/dismissed decisions."""
    out = []
    for job_id, e in cache.items():
        status = e.get("status")
        if status in POSITIVE:
            label = 1
        elif status == "dismissed":
            label = -1
        else:
            continue
        if not is_plausible_title(e.get("title", ""), strict=True):
            continue  # entries scraped as 'Read More' etc. teach nothing
        out.append((job_id, title_text(e.get("title", ""), e.get("company", "")), label))
    return out


def feedback_raw(job_ids, job_vecs, ex_ids, ex_vecs, labels, k, min_pos, min_neg):
    """(top-k mean similarity to positives) - (same for dismissed), leave-one-out. Returns (raw, active)."""
    labels = np.asarray(labels)
    pos, neg = labels == 1, labels == -1
    if pos.sum() < min_pos or neg.sum() < min_neg:
        return np.zeros(len(job_ids)), False
    sims = job_vecs @ ex_vecs.T
    col = {jid: c for c, jid in enumerate(ex_ids)}
    for r, jid in enumerate(job_ids):
        if jid in col:
            sims[r, col[jid]] = np.nan  # never let a job vote on itself

    def topk_mean(mask):
        s = np.sort(np.where(np.isnan(sims[:, mask]), -np.inf, sims[:, mask]), axis=1)[:, -int(k):]
        s = np.where(np.isinf(s), np.nan, s)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", category=RuntimeWarning)
            return np.nan_to_num(np.nanmean(s, axis=1), nan=0.0)

    return topk_mean(pos) - topk_mean(neg), True


# ---------------------------------------------------------------------------
# Putting it together
# ---------------------------------------------------------------------------


def score_jobs(jobs, cache, embedder, experience_text, cfg):
    """Sets job['score'] and job['score_detail'] for each job. Returns a small info dict for logging."""
    info = {"embedder": getattr(embedder, "name", "?"), "chunks": 0, "feedback_active": False}
    if not jobs:
        return info
    chunks = chunk_experience(experience_text)
    if not chunks:
        raise ValueError("experience_library.md produced no usable entries - see experience_library.example.md for the expected shape")
    chunks, chunk_vecs = dedupe_chunks(chunks, embedder.embed(chunks))
    info["chunks"] = len(chunks)

    sem = percentile_rank(semantic_raw(embedder.embed([job_text(j) for j in jobs]), chunk_vecs, cfg["semantic"]["top_k"]))

    ex = labelled_examples(cache)
    fcfg = cfg["feedback"]
    ids = [j["id"] for j in jobs]
    all_title_vecs = embedder.embed([title_text(j["title"], j["company"]) for j in jobs] + [t for _, t, _ in ex])
    fb_raw, active = feedback_raw(
        ids, all_title_vecs[: len(jobs)], [i for i, _, _ in ex], all_title_vecs[len(jobs):], [l for _, _, l in ex],
        fcfg["k"], fcfg["min_positive"], fcfg["min_negative"],
    )
    info["feedback_active"] = active
    fb = (percentile_rank(fb_raw) - 0.5) * 2 if active else np.zeros(len(jobs))

    w = cfg["weights"]
    total = float(w["semantic"] + w["title"] + w["feedback"]) or 1.0
    factors = cfg["location"]["factors"]
    for i, job in enumerate(jobs):
        t = title_score(job["title"], cfg["titles"])
        loc_class = job_location_class(job, cfg["location"])
        base = (w["semantic"] * sem[i] + w["title"] * t + w["feedback"] * (fb[i] + 1) / 2) / total
        job["score"] = round(float(base * factors[loc_class]), 3)
        job["score_detail"] = {
            "semantic": round(float(sem[i]), 2), "title": round(t, 2),
            "feedback": round(float(fb[i]), 2) if active else None,
            "location": loc_class, "location_factor": factors[loc_class],
        }
    return info

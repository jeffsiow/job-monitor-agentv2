"""Per-source health: scrapers break silently (site redesigns), so compare today's count to the last run."""
import json
from .cache import utc_today


def load_stats(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def evaluate_sources(counts, errors, previous):
    """counts: {name: n_postings_today}; errors: {name: message}; previous: loaded stats.
    Returns (health_list, new_stats). A source is flagged if it errored, or dropped to 0 / under 30% of its last count."""
    health, new_stats = [], {}
    today = utc_today()
    for name, n in counts.items():
        prev = (previous.get(name) or {}).get("count")
        flag, message = False, str(n) + " postings"
        if name in errors:
            flag, message = True, "failed: " + errors[name]
        elif prev and n == 0:
            flag, message = True, "returned 0 postings (was " + str(prev) + ")"
        elif prev and prev >= 10 and n < 0.3 * prev:
            flag, message = True, "returned " + str(n) + " postings (was " + str(prev) + ")"
        health.append({"name": name, "count": n, "previous": prev, "flag": flag, "message": message})
        # Don't overwrite a healthy baseline with a failed run's 0.
        keep_old = flag and prev
        new_stats[name] = {"count": prev if keep_old else n, "updated": (previous.get(name) or {}).get("updated", today) if keep_old else today}
    return health, new_stats

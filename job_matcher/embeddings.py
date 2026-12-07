"""Text embedders. FastEmbed (ONNX, no PyTorch) in production; a dependency-free lexical fallback.

Both return L2-normalised float32 matrices so cosine similarity is a plain dot product.
"""
import math
import os
import re
import zlib
from pathlib import Path

import numpy as np

_STOP = set("""a an and are as at be by for from has have in is it its of on or that the this to was were will with you your we our us
their they them i he she his her not but if than then so such can may must should would could about into over under per via etc""".split())


def _normalize(m):
    m = np.asarray(m, dtype=np.float32)
    if m.ndim == 1:
        m = m[None, :]
    norms = np.linalg.norm(m, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return m / norms


class LexicalEmbedder:
    """Hashed bag of words + bigrams with sub-linear term weighting. Deterministic and offline;
    used when the neural model is unavailable and as the test double."""

    name = "lexical"

    def __init__(self, dim=1024):
        self.dim = dim

    def embed(self, texts):
        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        for i, text in enumerate(texts):
            tokens = [t for t in re.findall(r"[a-z0-9][a-z0-9&+#.\-]*", (text or "").lower()) if t not in _STOP]
            grams = tokens + [a + "_" + b for a, b in zip(tokens, tokens[1:])]
            counts = {}
            for g in grams:
                counts[g] = counts.get(g, 0) + 1
            for g, c in counts.items():
                out[i, zlib.crc32(g.encode("utf-8")) % self.dim] += 1.0 + math.log(c)
        return _normalize(out)


class FastEmbedder:
    """BAAI/bge-small-en-v1.5 (~33 MB) through ONNX Runtime."""

    def __init__(self, model_name, cache_dir):
        from fastembed import TextEmbedding  # lazy: heavy import, optional dependency

        self.name = "fastembed:" + model_name
        Path(cache_dir).mkdir(parents=True, exist_ok=True)
        self._model = TextEmbedding(model_name=model_name, cache_dir=str(cache_dir))

    def embed(self, texts):
        if not texts:
            return np.zeros((0, 384), dtype=np.float32)
        return _normalize(np.array(list(self._model.embed(list(texts))), dtype=np.float32))


def model_cache_dir():
    return Path(os.environ.get("JOB_MATCHER_MODEL_CACHE") or Path.home() / ".cache" / "job-matcher" / "models")


def build_embedder(cfg):
    backend = cfg["semantic"]["backend"]
    if backend == "lexical":
        return LexicalEmbedder()
    try:
        return FastEmbedder(cfg["semantic"]["model"], model_cache_dir())
    except Exception as e:  # missing package, no network on first run, bad model name ...
        if backend == "fastembed":
            raise
        print("[WARN] Could not load embedding model (" + type(e).__name__ + ": " + str(e)
              + "). Falling back to lexical matching; scores will be rougher.")
        return LexicalEmbedder()

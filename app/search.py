"""Semantic search building blocks (Week 3). Pure NumPy, no I/O.

* `cosine_similarity` and `stable_top_k` are the same contract as Lab 03:
  safe for zero vectors; ties broken by ascending post_id.
* `HashingEncoder` is the default text encoder: a deterministic, dependency-free
  bag of word + character-trigram features hashed into a fixed-size vector.
  It captures shared words and word fragments ("run" / "running"), not real
  meaning. Set INSTAKILL_ENCODER=minilm (and `pip install sentence-transformers`)
  to use the pretrained all-MiniLM-L6-v2 model from Lab 03 instead.
"""
import hashlib
import os
import re

import numpy as np

TOKEN = re.compile(r"[a-z0-9#]+")


def cosine_similarity(query_vector: np.ndarray, corpus_vectors: np.ndarray) -> np.ndarray:
    query = np.asarray(query_vector, dtype=np.float64)
    corpus = np.asarray(corpus_vectors, dtype=np.float64)
    if corpus.size == 0:
        return np.zeros(0)
    dots = corpus @ query
    norms = np.linalg.norm(corpus, axis=1) * np.linalg.norm(query)
    return np.divide(dots, norms, out=np.zeros_like(dots), where=norms > 0)


def stable_top_k(scores: np.ndarray, post_ids: np.ndarray, k: int) -> np.ndarray:
    """Indices ordered by score descending, then post_id ascending; at most k of them."""
    scores, post_ids = np.asarray(scores), np.asarray(post_ids)
    k = max(0, min(int(k), len(scores)))
    if k == 0:
        return np.array([], dtype=int)
    return np.lexsort((post_ids, -scores))[:k]


class HashingEncoder:
    name = "hashing-v1"

    def __init__(self, dim: int = 1024):
        self.dim = dim

    def _features(self, text: str) -> list[str]:
        words = TOKEN.findall(text.lower())
        grams = [w[i:i + 3] for w in words if len(w) > 3 for i in range(len(w) - 2)]
        return [f"w:{w}" for w in words] + [f"g:{g}" for g in grams]

    def _bucket(self, feature: str) -> tuple[int, float]:
        digest = hashlib.md5(feature.encode()).digest()        # stable across runs (unlike hash())
        value = int.from_bytes(digest[:8], "little")
        return value % self.dim, (1.0 if (value >> 63) & 1 else -1.0)

    def encode(self, texts: list[str]) -> np.ndarray:
        matrix = np.zeros((len(texts), self.dim))
        for row, text in enumerate(texts):
            for feature in self._features(text):
                column, sign = self._bucket(feature)
                matrix[row, column] += sign * (2.0 if feature.startswith("w:") else 1.0)
        norms = np.linalg.norm(matrix, axis=1, keepdims=True)
        return np.divide(matrix, norms, out=np.zeros_like(matrix), where=norms > 0)


class MiniLMEncoder:
    name = "all-MiniLM-L6-v2"

    def __init__(self):
        from sentence_transformers import SentenceTransformer   # optional dependency

        self.model = SentenceTransformer(self.name, device="cpu")

    def encode(self, texts: list[str]) -> np.ndarray:
        return self.model.encode(texts, normalize_embeddings=True, convert_to_numpy=True)


def make_encoder():
    return MiniLMEncoder() if os.environ.get("INSTAKILL_ENCODER") == "minilm" else HashingEncoder()

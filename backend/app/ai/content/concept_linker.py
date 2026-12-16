from typing import Mapping, Sequence

import numpy as np


def assign_chunks(chunk_vecs: Mapping[str, Sequence[float]],
                  concept_vecs: Mapping[str, Sequence[float]],
                  min_similarity: float = 0.0,
                  ensure_coverage: bool = True,
                  min_chunks: int = 1) -> dict[str, str]:
    """Assign each chunk to its most similar concept (cosine). E5 similarities are compressed
    into a narrow band, so the default keeps the argmax rather than using an absolute cutoff.

    ensure_coverage: plain argmax leaves some concepts with NO chunk (a few chunks attract
    all the concepts), and a concept with no source text can never get questions - its stage
    stays "preparing" forever and blocks everything after it. So every concept that got
    nothing takes the most similar chunk from a concept that has more than one.

    min_chunks: a single title-only chunk ("THE WATER CYCLE", 15 characters) is no better than
    none: the lesson is rejected for lack of material and the stage never opens. Every concept
    below this count takes the most similar chunks from concepts that keep at least this many."""
    if not chunk_vecs or not concept_vecs:
        return {}
    cids = list(concept_vecs)
    kids = list(chunk_vecs)
    c = np.asarray([concept_vecs[k] for k in cids], dtype=float)
    c /= np.linalg.norm(c, axis=1, keepdims=True) + 1e-12
    v = np.asarray([chunk_vecs[k] for k in kids], dtype=float)
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-12
    sims = v @ c.T  # (chunks, concepts)

    owner = {i: int(np.argmax(sims[i])) for i in range(len(kids))}
    owner = {i: j for i, j in owner.items() if float(sims[i, j]) >= min_similarity}

    if ensure_coverage:
        need = max(1, min_chunks)
        counts = {j: 0 for j in range(len(cids))}
        for j in owner.values():
            counts[j] += 1
        for j in sorted(counts, key=counts.get):  # poorest concept first
            while counts[j] < need:
                donors = [i for i in range(len(kids))
                          if i in owner and owner[i] != j and counts[owner[i]] > need]
                if not donors:
                    break  # nothing left to share
                best = max(donors, key=lambda i: sims[i, j])
                counts[owner[best]] -= 1
                owner[best] = j
                counts[j] += 1
    return {kids[i]: cids[j] for i, j in owner.items()}




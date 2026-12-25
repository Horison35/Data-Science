"""One inference path for offline evaluation and HTTP requests."""
import json
import mmap
import sys
from itertools import chain
from pathlib import Path

STRATEGIES = ("popular", "recent", "related", "hybrid", "intent")


class Index:
    """Read-only lists of uint32 IDs, indexed by a dense integer key."""

    def __init__(self, path):
        if sys.byteorder != "little":
            raise RuntimeError("The index requires a little-endian CPU")
        with path.open("rb") as file:
            self.data = memoryview(mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)).cast("I")
        self.size = self.data[0] - 2
        if self.size < 0 or self.data[self.size + 1] != len(self.data):
            raise ValueError(f"Bad index: {path}")

    def __getitem__(self, key):
        if not 0 <= key < self.size:
            return ()
        return self.data[self.data[key + 1]:self.data[key + 2]]


class Recommender:
    def __init__(self, path="model"):
        path = Path(path)
        self.meta = json.loads((path / "model.json").read_text())
        self.indices = {key: Index(path / f"{key}.bin")
                        for key in ("recent", "intent", "bought", "neighbors")}
        self.stock = (path / "stock.bin").read_bytes()
        self.popular = self.meta["popular"]

    def recommend(self, visitor, k=10, strategy=None):
        strategy = strategy or self.meta["strategy"]
        if strategy not in STRATEGIES:
            raise ValueError("Unknown strategy")
        history = self.indices["intent" if strategy == "intent" else "recent"][visitor]
        if not history:
            return self.popular[:k], "popular"
        excluded = set(self.indices["bought"][visitor])
        candidates = []
        if strategy in ("hybrid", "intent", "recent"):
            slots = 20 if strategy == "recent" else 5
            candidates.extend([i for i in history if self.stock[i] and i not in excluded][:slots])
        if strategy in ("related", "hybrid", "intent"):
            # Reciprocal rank fusion across up to five seed items.
            scores = {}
            for pos, seed in enumerate(history[:5]):
                for rank, item in enumerate(self.indices["neighbors"][seed]):
                    scores[item] = scores.get(item, 0) + 1 / ((pos + 1) * (rank + 2))
            candidates.extend(sorted(scores, key=lambda i: (-scores[i], i)))
        result = []
        personalized = any(i not in excluded for i in candidates)
        for item in chain(candidates, self.popular):
            if item not in excluded:
                result.append(item)
                excluded.add(item)
                if len(result) == k:
                    break
        return result, "personalized" if personalized else "popular"

"""Portable top-20 lists for the public API, one fixed-size row per ID."""
from hashlib import file_digest
import json
import mmap
from pathlib import Path
from struct import Struct

ROW = Struct("<B20I")


class Snapshot:
    def __init__(self, path="service/snapshot"):
        path = Path(path)
        self.meta = json.loads((path / "manifest.json").read_text())
        with (path / "top20.bin").open("rb") as file:
            if file_digest(file, "sha256").hexdigest() != self.meta["sha256"]:
                raise ValueError("Invalid snapshot checksum")
            self.data = mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ)
        if len(self.data) != ROW.size * self.meta["rows"]:
            raise ValueError("Invalid snapshot length")

    def recommend(self, visitor, k=10):
        if not 0 <= visitor < self.meta["rows"]:
            return self.meta["popular"][:k], "popular"
        personal, *items = ROW.unpack_from(self.data, visitor * ROW.size)
        return items[:k], "personalized" if personal else "popular"

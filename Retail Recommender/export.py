"""Prepare the exact serving lists without packaging user histories."""
import argparse
from hashlib import file_digest
import json
from pathlib import Path

from recommender import Recommender
from service.snapshot import ROW, Snapshot


def export(source, dest):
    model = Recommender(source)
    dest.mkdir(exist_ok=True, parents=True)
    rows = model.indices["recent"].size
    with (dest / "top20.bin").open("wb") as file:
        for user in range(rows):
            items, kind = model.recommend(user, 20)
            if len(set(items)) != 20 or not all(model.stock[i] for i in items):
                raise ValueError(f"Invalid recommendations for {user}")
            if set(items).intersection(model.indices["bought"][user]):
                raise ValueError(f"Purchased item in results for {user}")
            file.write(ROW.pack(kind == "personalized", *items))
    with (dest / "top20.bin").open("rb") as file:
        checksum = file_digest(file, "sha256").hexdigest()
    meta = dict(strategy=model.meta["strategy"], cutoff=model.meta["cutoff"],
                rows=rows, popular=model.popular[:20], sha256=checksum)
    (dest / "manifest.json").write_text(json.dumps(meta, indent=2)+"\n")
    public = Snapshot(dest)
    for user in range(0, rows+1000, 431):
        for k in (1, 5, 10, 20):
            if public.recommend(user, k) != model.recommend(user, k):
                raise ValueError(f"Export mismatch for {user}, k={k}")
    print(f"Checked {rows} lists. SHA-256 {checksum}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, default=Path("model"))
    parser.add_argument("--dest", type=Path, default=Path("service/snapshot"))
    args = parser.parse_args()
    export(args.model, args.dest)

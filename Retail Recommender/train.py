"""Reproduce the weekly backtest and build a serving snapshot."""
import argparse
import json
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import polars as pl
from scipy.sparse import csr_matrix

from recommender import Recommender, STRATEGIES

DAY = 86_400_000
WEEK = 7 * DAY
T, U, I, E = "timestamp", "visitorid", "itemid", "event"
c = pl.col


def iso(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()


def save_json(path, obj):
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def load(data):
    raw = pl.read_csv(data / "events.csv", schema_overrides={
        U: pl.UInt32, I: pl.UInt32, "transactionid": pl.UInt32})
    events = raw.unique().select(T, U, I, E)
    parents = dict(pl.read_csv(data / "category_tree.csv").iter_rows())
    parts, sizes = [], []
    for n in (1, 2):
        file = data / f"item_properties_part{n}.csv"
        source = pl.scan_csv(file, schema_overrides={
            I: pl.UInt32, "property": pl.String, "value": pl.String})
        sizes.append(source.select(pl.len()).collect().item())
        parts.append(source.filter(c("property").is_in(["available", "categoryid"]))
                     .with_columns(c("value").cast(pl.UInt32)).collect())
    props = pl.concat(parts).sort([T, "value"])
    profile = dict(rows=raw.height, duplicates=raw.height-events.height,
                   visitors=raw[U].n_unique(), items=raw[I].n_unique(),
                   first=iso(raw[T].min()), last=iso(raw[T].max()),
                   events=dict(raw[E].value_counts().rows()),
                   clean_events=dict(events[E].value_counts().rows()),
                   orders=raw["transactionid"].drop_nulls().n_unique(),
                   categories=len(parents), roots=list(parents.values()).count(None),
                   properties=sizes, property_items=props[I].n_unique())
    return events, props, parents, profile


def write_index(path, keys, values):
    # Keys must be sorted. Offset 0 stores the header size, followed by
    # one starting position per key and a sentinel for the end of the data.
    counts = np.bincount(keys)
    header = np.r_[len(counts)+2, len(counts)+2, len(counts)+2+counts.cumsum()]
    with path.open("wb") as file:
        header.astype("<u4").tofile(file)
        np.asarray(values, dtype="<u4").tofile(file)


def catalog(props, parents, cutoff, n):
    latest = props.filter(c(T) < cutoff).unique([I, "property"], keep="last")
    stock = np.zeros(n, dtype=np.uint8)
    for_sale = latest.filter((c("property") == "available") & (c("value") == 1))
    stock[for_sale[I].to_numpy()] = 1
    category = np.full(n, -1, dtype=int)
    parent = np.full(n, -1, dtype=int)
    for item, cat in latest.filter(c("property") == "categoryid").select(I, "value").iter_rows():
        category[item] = cat
        if parents.get(cat) is not None:
            parent[item] = parents[cat]
    return stock, category, parent


def neighbors(path, recent, n, stock, category, parent, popularity):
    # Limit the contribution of heavy users before multiplying sparse matrices.
    rows = recent.filter(c("pos") < 30)
    matrix = csr_matrix((np.ones(rows.height, dtype=np.int32),
                         (rows[U].to_numpy(), rows[I].to_numpy())),
                        shape=(int(rows[U].max())+1, n))
    freq = np.bincount(rows[I].to_numpy(), minlength=n)
    pairs = (matrix.T @ matrix).tocoo()
    a, b, count = pairs.row, pairs.col, pairs.data
    mask = (a != b) & (count >= 2) & (stock[b] == 1)
    a, b, count = a[mask], b[mask], count[mask]
    sim = count / np.sqrt((freq[a]+10.) * (freq[b]+10.))
    near = defaultdict(list)
    for j in np.lexsort((b, -sim, a)):
        if len(near[a[j]]) < 15:
            near[a[j]].append(int(b[j]))
    cats, groups = defaultdict(list), defaultdict(list)
    for i in popularity:
        for index, key in [(cats, category[i]), (groups, parent[i])]:
            if key >= 0 and len(index[key]) < 16:
                index[key].append(i)
    keys, values = [], []
    for i in np.flatnonzero(freq):
        pool = near.get(i, []) + cats.get(category[i], []) + groups.get(parent[i], [])
        selected = [x for x in dict.fromkeys(pool) if x != i][:15]
        keys.extend([i] * len(selected))
        values.extend(selected)
    write_index(path / "neighbors.bin", np.array(keys, dtype=int), values)
    return len(a)


def fit(events, props, parents, cutoff, path, strategy):
    train = events.filter(c(T) < cutoff)
    n = max(train[I].max(), props.filter(c(T) < cutoff)[I].max())+1
    stock, category, parent = catalog(props, parents, cutoff, n)
    stock.tofile(path / "stock.bin")
    # Unique visitors per item over the past fortnight.
    pop = (train.filter(c(T) >= cutoff-14*DAY).group_by(I).agg(c(U).n_unique())
           .sort([U, I], descending=[True, False]))
    popularity = [i for i in pop[I] if stock[i]]
    pairs = train.group_by(U, I).agg(
        c(T).max(), (c(E) == "transaction").any().alias("bought"),
        (c(E) == "addtocart").any().alias("cart"), pl.len().alias("hits"))
    bought = pairs.filter("bought").sort([U, I])
    write_index(path / "bought.bin", bought[U].to_numpy(), bought[I].to_numpy())
    recent = pairs.sort([U, T, I], descending=[False, True, False]).with_columns(
        (c(I).cum_count().over(U)-1).alias("pos"))
    intent = (pairs.with_columns(
        ((1+3*c("cart").cast(pl.Float64)+c("hits").log()) *
         (2.0 ** ((c(T)-cutoff)/(7*DAY)))).alias("score"))
        .sort([U, "score", T, I], descending=[False, True, True, False])
        .with_columns((c(I).cum_count().over(U)-1).alias("pos")))
    for name, frame in [("intent", intent), ("recent", recent)]:
        short = frame.filter(c("pos") < 20)
        write_index(path / f"{name}.bin", short[U].to_numpy(), short[I].to_numpy())
    links = neighbors(path, recent, n, stock, category, parent, popularity)
    max_bought = int(bought.group_by(U).len()["len"].max() or 0)
    if len(popularity) < max_bought+20:
        raise ValueError("Insufficient stock for 20 unique recommendations")
    meta = dict(strategy=strategy, cutoff=iso(cutoff), train_rows=train.height,
                users=train[U].n_unique(), in_stock=int(stock.sum()), links=links,
                popular=popularity[:max_bought+20])
    save_json(path / "model.json", meta)
    return {k: v for k, v in meta.items() if k != "popular"}


def evaluate(model, events, cutoff, strategies):
    purchases = events.filter((c(T) >= cutoff) & (c(T) < cutoff+WEEK) &
                              (c(E) == "transaction"))
    for user, items in purchases.group_by(U).agg(c(I).unique()).sort(U).iter_rows():
        warm = bool(model.indices["recent"][user])
        for method in strategies:
            top, _ = model.recommend(user, 10, method)
            matches = set(top).intersection(items)
            yield dict(start=iso(cutoff), method=method, warm=warm,
                       recall=len(matches)/len(items), hit=int(bool(matches)),
                       targets=len(items), matches=len(matches))


def summarize(rows, methods):
    results = {}
    for method in methods:
        results[method] = {}
        for group in ("warm", "cold", "all"):
            part = [r for r in rows if r["method"] == method and
                    (group == "all" or r["warm"] == (group == "warm"))]
            results[method][group] = dict(
                cases=len(part), hits=sum(r["hit"] for r in part),
                targets=sum(r["targets"] for r in part),
                matches=sum(r["matches"] for r in part),
                recall10=sum(r["recall"] for r in part)/len(part),
                hitrate10=sum(r["hit"] for r in part)/len(part))
    return results


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=Path("."))
    parser.add_argument("--out", type=Path, default=Path("."))
    args = parser.parse_args()
    reports, model = args.out / "reports", args.out / "model"
    for folder in (reports, model):
        folder.mkdir(parents=True, exist_ok=True)
    events, props, parents, profile = load(args.data)
    save_json(reports / "data.json", profile)
    print(profile, flush=True)
    end = int(datetime(2015, 9, 18, 3, tzinfo=timezone.utc).timestamp()*1000)
    selected = None
    for stage, weeks in [("validation", (4, 3)), ("test", (2, 1))]:
        methods = STRATEGIES if selected is None else tuple(dict.fromkeys(["popular", "recent", selected]))
        rows, folds = [], []
        for days_back in weeks:
            cutoff = end - days_back*WEEK
            with tempfile.TemporaryDirectory() as tmp:
                info = fit(events, props, parents, cutoff, Path(tmp), selected or "popular")
                batch = list(evaluate(Recommender(tmp), events, cutoff, methods))
            folds.append(dict(training=info, end=iso(cutoff+WEEK), scores=summarize(batch, methods)))
            rows.extend(batch)
            print(stage, iso(cutoff), flush=True)
        scores = summarize(rows, methods)
        if selected is None:
            selected = max(methods, key=lambda m: scores[m]["warm"]["recall10"])
        print(stage, selected, scores, flush=True)
        save_json(reports / f"{stage}.json", dict(selected=selected, scores=scores, folds=folds))
    print(fit(events, props, parents, end, model, selected))


if __name__ == "__main__":
    main()

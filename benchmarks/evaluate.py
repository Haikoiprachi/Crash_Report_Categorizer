"""Grouping benchmark on the labelled sample.

    python benchmarks/evaluate.py data/labelled-sample.txt [--seeds 5]

Prints (1) a comparison of grouping approaches, (2) issue-disjoint dev/validation
threshold tuning over several seeds, (3) known-vs-new-issue behaviour and
(4) per-issue results and every error of the chosen configuration.
The issue_id label is read only here, to score; the grouping code never sees it.
"""
from __future__ import annotations

import argparse
import itertools
import random
import re
import statistics
import sys
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from crashcat.matching import MatchParams  # noqa: E402
from crashcat.parsing import RawBlock, build_report, iter_blocks  # noqa: E402
from crashcat.signature import build_signature  # noqa: E402
from crashcat.stack import infer_app_prefix, parse_stack  # noqa: E402
from crashcat.tracker import Tracker  # noqa: E402

Labelled = list[tuple[RawBlock, str]]


def load(path: str) -> Labelled:
    text = Path(path).read_text(encoding="utf-8")
    return [(b, b.fields["issue_id"]) for b in iter_blocks(text.splitlines()) if "issue_id" in b.fields]


# ---------------------------------------------------------------- metrics

def pair_counts(clusters: dict[str, str], labels: dict[str, str]) -> tuple[int, int, int, int]:
    """(true positive, false positive, false negative, true negative) over report pairs."""
    by_cluster, by_label = Counter(), Counter()
    joint = Counter()
    for rid, cluster in clusters.items():
        by_cluster[cluster] += 1
        by_label[labels[rid]] += 1
        joint[(cluster, labels[rid])] += 1
    pairs = lambda n: n * (n - 1) // 2  # noqa: E731
    tp = sum(pairs(n) for n in joint.values())
    predicted = sum(pairs(n) for n in by_cluster.values())
    actual = sum(pairs(n) for n in by_label.values())
    total = pairs(len(clusters))
    fp, fn = predicted - tp, actual - tp
    return tp, fp, fn, total - tp - fp - fn


def scores(clusters: dict[str, str], labels: dict[str, str]) -> dict[str, float]:
    tp, fp, fn, tn = pair_counts(clusters, labels)
    precision = tp / (tp + fp) if tp + fp else 1.0
    recall = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "precision": precision, "recall": recall, "f1": f1,
        "false_merge_rate": fp / (fp + tn) if fp + tn else 0.0,   # wrong pairs joined / all different-issue pairs
        "false_split_rate": fn / (tp + fn) if tp + fn else 0.0,   # same-issue pairs separated / all same-issue pairs
        "clusters": len(set(clusters.values())),
        "true_issues": len(set(labels[r] for r in clusters)),
    }


# ------------------------------------------------------------ approaches

def hybrid(blocks: list[RawBlock], params: MatchParams = MatchParams()) -> dict[str, str]:
    tracker = Tracker(params)
    tracker.ingest_blocks("sample", blocks)
    return {r.id: i.id for i in tracker.issues.values() for r in i.reports}


class Features:
    """Per-report features shared by the baseline approaches."""

    def __init__(self, blocks: list[RawBlock]) -> None:
        reports = [r for r in map(build_report, blocks) if hasattr(r, "trace")]
        prefix = infer_app_prefix(f.symbol for r in reports for s in parse_stack(r.trace) for f in s.frames)
        self.ids = [r.id for r in reports]
        self.signatures = [build_signature(r.trace, prefix) for r in reports]
        self.text = [re.sub(r":\d+\)", ")", r.trace) for r in reports]


def by_key(features: Features, key) -> dict[str, str]:
    return {i: str(key(s)) for i, s in zip(features.ids, features.signatures)}


def single_linkage(n: int, similar) -> list[int]:
    parent = list(range(n))

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j in itertools.combinations(range(n), 2):
        if similar(i, j):
            parent[find(i)] = find(j)
    return [find(i) for i in range(n)]


def tfidf_clusters(features: Features, threshold: float) -> dict[str, str]:
    from sklearn.feature_extraction.text import TfidfVectorizer

    matrix = TfidfVectorizer(analyzer="char_wb", ngram_range=(3, 5), sublinear_tf=True).fit_transform(features.text)
    sims = (matrix @ matrix.T).toarray()
    roots = single_linkage(len(features.ids), lambda i, j: sims[i, j] >= threshold)
    return {i: str(r) for i, r in zip(features.ids, roots)}


def frame_sequence_clusters(features: Features, threshold: float) -> dict[str, str]:
    seqs = [s.frames for s in features.signatures]
    roots = single_linkage(
        len(seqs),
        lambda i, j: features.signatures[i].root_type == features.signatures[j].root_type
        and SequenceMatcher(None, seqs[i], seqs[j], autojunk=False).ratio() >= threshold,
    )
    return {i: str(r) for i, r in zip(features.ids, roots)}


def compare_approaches(data: Labelled) -> None:
    blocks = [b for b, _ in data]
    labels = {build_report(b).id: label for b, label in data}
    features = Features(blocks)
    rows = {
        "A exception type only": by_key(features, lambda s: s.root_type),
        "B type + top app frame": by_key(features, lambda s: (s.root_type, s.frames[:1])),
        "C type + exact app frames (strict fingerprint)": by_key(features, lambda s: (s.root_type, s.frames)),
        "D TF-IDF char 3-5grams, cosine>=0.90": tfidf_clusters(features, 0.90),
        "D TF-IDF char 3-5grams, cosine>=0.80": tfidf_clusters(features, 0.80),
        "E frame-sequence ratio>=0.70 (single linkage)": frame_sequence_clusters(features, 0.70),
        "E frame-sequence ratio>=0.50 (single linkage)": frame_sequence_clusters(features, 0.50),
        "G hybrid (crashcat, online, in file order)": hybrid(blocks),
    }
    print("\n1. APPROACH COMPARISON (all 500 labelled reports)")
    header = f"{'approach':50} {'prec':>6} {'recall':>6} {'F1':>6} {'FMR':>8} {'FSR':>7} {'clusters':>8}"
    print(header + f"   (true issues: {len(set(labels.values()))})")
    for name, clusters in rows.items():
        s = scores(clusters, labels)
        print(f"{name:50} {s['precision']:6.3f} {s['recall']:6.3f} {s['f1']:6.3f} "
              f"{s['false_merge_rate']:8.5f} {s['false_split_rate']:7.4f} {s['clusters']:8d}")
    print("FMR = false merge rate (different-issue pairs wrongly joined); FSR = false split rate.")


# ----------------------------------------------- dev/validation tuning

GRID = {
    "min_shared_frames": [1, 2, 3, 4],
    "partial_similarity": [0.5, 0.7, 0.8, 0.9, 1.0],
    "same_frames_similarity": [0.0, 0.3, 0.5, 0.7],
}


def run_params(data: Labelled, params: MatchParams) -> dict[str, float]:
    labels = {build_report(b).id: label for b, label in data}
    return scores(hybrid([b for b, _ in data], params), labels)


def tune(data: Labelled, seeds: int) -> None:
    issues = sorted({label for _, label in data})
    print(f"\n2. THRESHOLD TUNING: issue-disjoint dev/validation split, {seeds} seeds, grid of "
          f"{len(list(itertools.product(*GRID.values())))} settings")
    print("   (dev = 50% of issues, validation = the other 50%: the validation issues are never seen when tuning)")
    chosen, val_f1, val_prec, default_val = [], [], [], []
    for seed in range(seeds):
        rng = random.Random(seed)
        dev_issues = set(rng.sample(issues, len(issues) // 2))
        dev = [(b, l) for b, l in data if l in dev_issues]
        val = [(b, l) for b, l in data if l not in dev_issues]
        best = max(
            (MatchParams(**dict(zip(GRID, combo))) for combo in itertools.product(*GRID.values())),
            key=lambda p: (round(run_params(dev, p)["f1"], 6), run_params(dev, p)["precision"],
                           -abs(p.min_shared_frames - 2)),
        )
        result = run_params(val, best)
        chosen.append(best)
        val_f1.append(result["f1"]); val_prec.append(result["precision"])
        default_val.append(run_params(val, MatchParams())["f1"])
        print(f"   seed {seed}: tuned on dev -> shared>={best.min_shared_frames} partial>={best.partial_similarity} "
              f"same-frames>={best.same_frames_similarity} | validation F1 {result['f1']:.4f} "
              f"precision {result['precision']:.4f} (default settings: F1 {default_val[-1]:.4f})")
    print(f"   validation F1 mean {statistics.mean(val_f1):.4f} (min {min(val_f1):.4f}); "
          f"default-settings F1 mean {statistics.mean(default_val):.4f}")
    print(f"   chosen settings: {Counter((p.min_shared_frames, p.partial_similarity, p.same_frames_similarity) for p in chosen).most_common(3)}")
    print("   Note: tuning a report-level random split would be optimistic, because reports of the same issue")
    print("   would sit on both sides; the issue-disjoint split above avoids that.")

    print("\n   Sensitivity of F1 to each setting (others at default), full sample:")
    for name, values in GRID.items():
        row = []
        for value in values:
            s = run_params(data, MatchParams(**{**MatchParams().__dict__, name: value}))
            row.append(f"{value}: P={s['precision']:.3f} R={s['recall']:.3f}")
        print(f"   {name:24} " + " | ".join(row))


# ------------------------------------------------ known vs new issues

def known_vs_new(data: Labelled, seeds: int) -> None:
    print(f"\n3. KNOWN vs NEW ISSUES ({seeds} seeds): 25% of issues are hidden from the history file")
    issues = sorted({label for _, label in data})
    known_ok, known_total, new_ok, new_total = [], [], [], []
    for seed in range(seeds):
        rng = random.Random(100 + seed)
        hidden = set(rng.sample(issues, max(1, len(issues) // 4)))
        seen_count: Counter = Counter()
        history, incoming = [], []
        for block, label in data:
            if label in hidden:
                incoming.append((block, label))
            else:
                seen_count[label] += 1
                (history if seen_count[label] <= 0.5 * sum(1 for _, l in data if l == label) else incoming).append((block, label))
        tracker = Tracker()
        tracker.ingest_blocks("history", [b for b, _ in history])
        history_ids = {build_report(b).id for b, _ in history}
        label_of = {build_report(b).id: l for b, l in data}
        tracker.ingest_blocks("incoming", [b for b, _ in incoming])
        issue_of = {r.id: i for i in tracker.issues.values() for r in i.reports}
        ok = [0, 0]
        for block, label in incoming:
            report_id = build_report(block).id
            issue = issue_of[report_id]
            history_labels = Counter(label_of[r.id] for r in issue.reports if r.id in history_ids)
            if label in hidden:   # genuinely new: must not land in an issue that holds history reports
                new_total.append(1); new_ok.append(0 if history_labels else 1)
            else:                 # known: must land in the issue holding its own history
                known_total.append(1)
                known_ok.append(1 if history_labels and history_labels.most_common(1)[0][0] == label else 0)
    print(f"   known-issue reports attached to their own issue : {sum(known_ok)}/{len(known_total)} "
          f"= {sum(known_ok) / len(known_total):.4f}")
    print(f"   new-issue reports kept apart from existing ones : {sum(new_ok)}/{len(new_total)} "
          f"= {sum(new_ok) / len(new_total):.4f}")


# ------------------------------------------------------ error analysis

def error_analysis(data: Labelled) -> None:
    blocks = [b for b, _ in data]
    labels = {build_report(b).id: label for b, label in data}
    clusters = hybrid(blocks)
    joint: dict[str, Counter] = defaultdict(Counter)
    spread: dict[str, Counter] = defaultdict(Counter)
    for rid, cluster in clusters.items():
        joint[cluster][labels[rid]] += 1
        spread[labels[rid]][cluster] += 1
    print("\n4. PER-ISSUE RESULTS (chosen configuration, all 500 reports)")
    print(f"   {'issue':9} {'reports':>7} {'pieces':>6} {'largest piece':>13}  purity of its clusters")
    for label in sorted(spread):
        pieces = spread[label]
        purity = min(joint[c][label] / sum(joint[c].values()) for c in pieces)
        print(f"   {label:9} {sum(pieces.values()):7d} {len(pieces):6d} {max(pieces.values()):13d}  {purity:.3f}")
    print("   False merges:", [dict(c) for c in joint.values() if len(c) > 1] or "none")
    print("   False splits:", {l: dict(c) for l, c in spread.items() if len(c) > 1} or "none")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("labelled")
    parser.add_argument("--seeds", type=int, default=5)
    args = parser.parse_args()
    data = load(args.labelled)
    print(f"Loaded {len(data)} labelled reports, {len({l for _, l in data})} issues")
    compare_approaches(data)
    tune(data, args.seeds)
    known_vs_new(data, args.seeds)
    error_analysis(data)


if __name__ == "__main__":
    main()

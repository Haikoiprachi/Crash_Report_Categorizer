# DESIGN.md

All numbers come from `benchmarks/results/` and can be regenerated (see README). "Labelled" = the 500 labelled reports (37 issues).

## 1. Same issue: how are two reports judged to share a bug?
A report is reduced to a **signature**: (a) root-cause exception type (innermost `Caused by`), (b) the **app's own frames** from the root cause outwards, as `Class.method` with line numbers removed, anonymous/lambda numbers normalised (`$1`→`$`) and recursion collapsed, (c) the root-cause message with ids, numbers and hex masked. The app's namespace is inferred (commonest non-platform prefix, `com.driftwood.`), so no package is hard-coded. Traces with no app frames use their first six frames.

Two signatures are the same bug if the root type matches and either the frame lists are **equal** and messages are at least 50% similar (word Jaccard, so `Unknown entry type: VOICE/VIDEO` merges), or they **share ≥2 frames** and messages are ≥90% similar. Both gates are needed: frames keep apart bugs with identical messages (`lateinit property binding…` thrown from two different fragments), the message keeps apart bugs sharing plumbing (`HTTP 401 …/me` vs `HTTP 500 …/entries`).

| Approach (labelled) | Precision | Recall | F1 | Clusters (true 37) |
|---|---|---|---|---|
| A exception type only | 0.593 | 1.000 | 0.745 | 24 |
| B type + top app frame | 0.940 | 0.872 | 0.905 | 37 |
| C type + exact app frames | 1.000 | 0.862 | 0.926 | 44 |
| D TF-IDF char 3–5-grams, cos ≥0.90 / ≥0.80 | 1.000 / 0.980 | 0.783 / 0.938 | 0.879 / 0.959 | 107 / 71 |
| E frame-sequence ratio ≥0.70 / ≥0.50 | 1.000 / 0.947 | 0.978 / 1.000 | 0.989 / 0.973 | 40 / 35 |
| **Chosen hybrid (online, file order)** | **1.000** | **0.9997** | **0.9998** | **38** |

Rejected: A and B merge unrelated bugs; C splits one bug that arrives through different call paths; TF-IDF at the two thresholds tried either splits across releases (0.90) or merges twins (0.80); E is the closest rival but compares all pairs (O(n²)) and has no message check. Embeddings and LLM calls were not tried: the deterministic signal already separates the data, and it is auditable and offline.

**False merges** are prevented by: type equality, the two-gate rule, taking the best-matching issue only, and never matching on exception type alone. One bridging exception: if a new report is compatible with *two* existing issues, they are one bug and are merged, **the older ID surviving** (`merged_into` keeps the alias). This repaired the SQLite "database is locked" bug, which first appeared as two issues (sync path vs UI path) and is one issue in the labelled data.

**Evidence and its limits.** On labelled: false-merge rate 0.0000, false-split rate 0.0003; the only error is `issue-37` (3 reports) split in two. Thresholds were tuned with issue-disjoint dev/validation splits (5 seeds, 80 settings): validation F1 0.9986 mean (min 0.9969) vs 0.9998 for the shipped defaults; the defaults are deliberately the precision-first setting. **These scores are optimistic**: I designed the rules while looking at all 500 labelled reports, so the final 1.000 precision is not a held-out result; the issue-disjoint split only shows the *thresholds* are not fragile. Known vs new (5 seeds, 25% of issues hidden): 99.2% of reports of known issues re-attach correctly; 100% of reports of hidden issues stay out of existing issues.

## 2. Importance
`impact = crashed users + 0.25 × users who only saw caught errors`, counted over **distinct user IDs in the latest file only**; ties break on current reports, lifetime users, lifetime reports. Reports without a user ID add to report counts but never to users, so they cannot be mistaken for "one common user". Rejected: raw report count (one looping device dominates — the test `more_distinct_users_ranks_higher_than_more_reports`); lifetime users (a fixed bug stays on top; quiet issues have impact 0 and sink). The 0.25 weight is a judgement, not a tuned value. Nothing after the current file is read.

## 3. Identity across releases
IDs are sequential (`ISS-0001`), assigned once and never reused; the release is not part of the identity, and line numbers are not in the signature, so most releases need no special handling. For moved/renamed code, a third matching tier applies when **no existing issue shares frames**: the report must come from a **release newer than any release the candidate issue has been seen in**, carry the same informative (≥2 words) masked message and root type, share a source file, and match **exactly one** issue; otherwise it is a new issue. Evidence: `Draft … already committed` goes from `DraftStore.autosave` (4.1–4.2) to `DraftRepository.persistDraft` (4.3+) and stays `ISS-0007` through all four weeks (225/275/220/247 reports). The release condition is what keeps same-release twins apart (tested). Quiet issues stay indexed, so a returning bug recovers its ID (`ISS-0022` goes new → quiet → back → ongoing).

## 4. What breaks first at 1,000× volume
Measured (`benchmarks/results/scale.txt`): ~9,000 reports/s, linear (24k reports 2.8 s; 98k reports 11.1 s). Matching cost depends on candidate issues sharing a frame (inverted index), not on report count: 2,000 issues ingest fast (test). **Memory breaks first**: ≈2.7 KB per report (traces and user sets held in RAM; 392 MB at 98k), so ≈65 GB at 24M reports, and the gzip-JSON state file grows with it. Compute is not the limit (≈45 min single core for 24M). Fix: keep only counters, HyperLogLog user sketches and per-file aggregates per issue in memory; move report rows and traces to an on-disk store (SQLite/Parquet) keyed by issue; shard by root exception type.

## Assumptions
A report is invalid if the header is malformed, any of time/release/device/crashed is empty, `time` is not ISO-8601, `crashed` is not yes/no, or no `at …(…)` frame exists. Validity is checked before duplication; an ID is "read" only when valid; the first copy of a duplicate wins. Re-ingesting a byte-identical file (SHA-256) is a no-op, so statuses cannot drift. The labelled file is not a weekly import. Status compares with the previous *ingested* file.

## Known limitations
Identical stacks with different messages merge if the message is ≥50% similar (two status codes at one call site would merge). Twin bugs sharing a single frame are kept apart, which splits a bug whose variants share only one frame (`issue-37`). Renames in the same release, or of messageless exceptions (bare NPE), become new issues. Obfuscated (R8) names and non-`at …(file:line)` formats are unsupported. Not production-hardened: single process, one state file, no concurrency.

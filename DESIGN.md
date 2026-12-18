# DESIGN.md

This document answers the four questions in the assignment. Sections marked **[EVIDENCE]** must be filled in with results from running the program on `labelled-sample.txt` and the week 1-4 files before submission. Do not submit placeholder text.

## 1. Same issue: how are two reports matched?

**Chosen.** Each report gets a fingerprint made of its exception type, a normalised message template, and its top three application stack frames, with line numbers excluded. Reports with identical fingerprints join the same issue immediately. Reports without an exact match are compared to existing issues with a weighted similarity score (frame-set Jaccard, exception type, and message-token similarity). A match at or above a threshold joins that issue and records the new fingerprint as an alias.

**Why.** Exact fingerprints are precise and cheap, so most reports are resolved without fuzzy comparison. The fuzzy step only handles the cases the README highlights: changed values in messages, renamed methods, and wrapped exceptions. Aliases make later matches exact, so the fuzzy step runs rarely.

**Rejected.**
- *Full stack trace equality.* Line numbers change between releases, so this splits one bug into many issues.
- *Message equality alone.* Many different bugs share generic messages such as `timeout` or `null`, so this merges unrelated issues.
- *Top frame only.* Too coarse. Several different bugs can crash in the same utility method, such as `roundToInt`.
- *Machine-learned clustering.* No labelled training data beyond 500 reports, and it is hard to explain to a developer why two reports were grouped.

**Evidence.** [EVIDENCE: pairwise precision and recall on `labelled-sample.txt` for exact-only matching, and for exact plus fuzzy matching at the chosen threshold. Include the threshold sweep table and the number of issues produced.]

## 2. Importance: how are issues ranked?

**Chosen.** An ordered key: (1) distinct users in the current file, (2) distinct users in the last two files, (3) crashed reports in the current file, (4) issue ID for a deterministic order.

**Why.** The assignment asks for issues hurting the most people right now. Distinct users measures people directly, and report counts can be inflated by one user who crashes repeatedly. Using the current file first makes the list reflect the present. The two-file window stops an issue that happened to fall into a quiet week from dropping straight to the bottom.

**Rejected.**
- *Total reports.* Dominated by a few users in a crash loop.
- *Total distinct users across all time.* Old issues that were fixed and are now `quiet` would stay at the top.
- *Weighted composite score.* Harder to justify and to test. The ordered key gives the same behaviour with fewer assumptions.

**Evidence.** [EVIDENCE: the top five issues for week 4, with their user counts, and a note on whether the order matches intuition from the stack traces.]

## 3. Identity: how do reports find their issue after a release renames code?

**Chosen.** Issue IDs are assigned once and never reused. Every fingerprint that joins an issue is stored as an alias. When a new release renames a method, the first report with the new fingerprint goes through fuzzy matching, which scores high on exception type and message template and reasonable on frame overlap. It joins the existing issue, and its new fingerprint becomes an alias. Later reports with that fingerprint match exactly.

**Why.** Renames usually change one or two frames, not the whole trace, and the exception type and message template usually stay stable. Recording aliases keeps matching fast and keeps the decision traceable: a developer can see every fingerprint that belongs to an issue.

**Rejected.**
- *Re-clustering everything each week.* Issue IDs would change between runs, breaking the stability requirement.
- *Matching on the release number.* Releases are not stable keys; many issues span several releases.
- *Matching only on source file path.* Files are frequently moved or split, which would create false splits.

**Evidence.** [EVIDENCE: the number of aliases created per issue in weeks 1-4, and a case where a renamed frame was matched through fuzzy matching, with the score.]

## 4. Scale: what breaks first at 1,000 times the reports?

**Expected order of failure.**

1. **Fuzzy matching.** Each new non-exact report is compared to every issue, so cost grows with reports times issues. Mitigation: bucket issues by exception type and top frame so only a small candidate set is scored. This turns the scan into a dictionary lookup in most cases.
2. **Per-user storage.** The distinct-user table grows with users times issues. Mitigation: move exact distinct counts to a HyperLogLog sketch if memory or query time becomes a problem. The approximation error is small and acceptable for ranking.
3. **Single-threaded parsing and writes.** Mitigation: parse files in parallel, then apply their results sequentially in file order so state stays deterministic.
4. **The SQLite file.** A single-user local file handles millions of rows, but concurrent writers would conflict. Mitigation if needed: a proper server database.

**What I would not change.** The fingerprint and lifecycle logic are per-report and per-issue, so they scale linearly and do not need redesign.

**Evidence.** [EVIDENCE: a timing run on a synthetic dataset generated by duplicating `labelled-sample.txt` with random user IDs and noise, at 1x, 10x, and 100x, showing where time grows faster than linear.]

## Assumptions

- Input is UTF-8 with possible invalid bytes. Files are processed as text, not binary.
- The Java/Kotlin stack trace format in the sample is representative of the internal datasets. Other formats would need new frame-filtering rules.
- Users are anonymous IDs; no personal data is stored beyond these IDs.

## Known limitations

- Fuzzy matching can still merge two genuinely different bugs that share an exception type, message template, and top frame. This is most likely in very generic exceptions and is the main risk to grouping accuracy.
- Renames that also change the exception type will create a new issue. The next related report may be linked through the fuzzy path, but this is not guaranteed.
- The threshold is tuned on one labelled dataset and may need adjustment on the hidden internal datasets.

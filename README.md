# crashcat: Crash Report Categoriser

Reads weekly crash-report files in order, groups the reports into issues (one per underlying bug), keeps stable issue IDs across weeks, tracks each issue as `new` / `ongoing` / `back` / `quiet`, and ranks issues by how many users they are hurting in the latest file. A command-line tool; the design is explained in [DESIGN.md](DESIGN.md).

## Install (nothing to download or build)
You only need **Python 3.10 or newer**. The program uses the standard library only, so there is no `pip install` step.

* Linux: usually installed; check with `python3 --version`.
* macOS: `brew install python` or download from <https://www.python.org/downloads/>.
* Windows: download from <https://www.python.org/downloads/> and tick "Add Python to PATH". Use `python` instead of `python3` below.

Unzip the supplied sample data so the files are in `data/`:
```
data/reports-week1.txt  data/reports-week2.txt  data/reports-week3.txt  data/reports-week4.txt  data/labelled-sample.txt
```

## Run
```bash
python3 -m crashcat reset                                   # forget everything read so far
python3 -m crashcat ingest data/reports-week1.txt data/reports-week2.txt \
                           data/reports-week3.txt data/reports-week4.txt
```
After **each** file it prints the file summary (reports added to issues / duplicates / invalid, with the reason for every invalid report), then the ranked issue table (rank, ID, status, users and reports "this file / all files", first and last report time, releases, title). Files may also be given in separate commands: state is saved to `.crashcat-state.json.gz` and the next command continues from it (use `--state PATH` to choose another file).

```bash
python3 -m crashcat issues --top 20           # the ranked list as of the latest file
python3 -m crashcat show ISS-0007             # one issue: stats, example stack trace, every report
python3 -m crashcat show ISS-0007 --traces    # ... with every report's full stack trace
python3 -m crashcat reset                     # clear state (run this before another dataset)
```
Re-reading a byte-identical file changes nothing. A file that cannot be opened is reported and skipped; a malformed report is counted as invalid and never stops the run. `./demo.sh` is a ready screen-recording walkthrough (weeks 1–2, one issue in detail, weeks 3–4).

## Web interface (optional)
```bash
python3 -m crashcat serve            # then open http://127.0.0.1:8000
```
Pick the weekly files (they are imported in name order), then read the ranked table with status badges and a per-week history strip. Choose "View as of" to see any earlier week, and click an issue for its example stack trace and reports. It uses the same state file and the same backend as the CLI, needs no extra install, listens on localhost only by default, and works with keyboard and screen reader (labelled controls, table headers, live status messages, visible focus, light and dark themes).

## Tests and benchmarks (optional, need `pip install -r requirements-dev.txt`)
```bash
python3 -m pytest --cov=crashcat --cov-report=term-missing   # 93 tests, 99% coverage; sample-data tests are skipped if data/ is empty
python3 benchmarks/evaluate.py data/labelled-sample.txt      # grouping accuracy, baselines, tuning, known-vs-new, errors
python3 benchmarks/scale.py data --copies 1 4                # throughput and memory
```
Saved outputs are in `benchmarks/results/`. Set `CRASHCAT_DATA=/path` if the data lives elsewhere.

## Results on the supplied data
| file | added | duplicates | invalid | issues after |
|---|---|---|---|---|
| week 1 | 5525 | 54 | 19 | 38 |
| week 2 | 6275 | 71 | 19 | 41 |
| week 3 | 6272 | 52 | 19 | 42 |
| week 4 | 6338 | 76 | 19 | 42 |

Labelled sample: pairwise precision 1.000, recall 0.9997 (see DESIGN.md for why this is optimistic).

## Layout
`crashcat/parsing.py` blocks → validated reports · `stack.py` exception chain and frame normalisation · `signature.py` bug-identifying features · `matching.py` issue matching with inverted indexes · `issues.py` issue statistics and status · `tracker.py` session state and ingestion · `ranking.py` importance · `storage.py` save/load · `views.py` display-ready issue rows shared by both interfaces · `cli.py` · `web.py` + `static/` web interface.

## Environment, AI use, assumptions
* **Operating system used:** Linux (Python 3.13). <!-- EDIT: confirm or replace with the OS you ran it on -->
* **How AI was used:** <!-- EDIT: describe your own use. Draft: "Claude (Anthropic) helped analyse the dataset, design and write the code and tests, and draft the documentation; I reviewed the design, ran everything and take responsibility for it." -->
* **Assumptions:** listed under "Assumptions" and "Known limitations" in DESIGN.md (what counts as invalid, first duplicate wins, status is relative to the previous ingested file, identical file re-import is a no-op).

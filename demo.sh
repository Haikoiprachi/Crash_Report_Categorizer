#!/usr/bin/env bash
# Screen-recording walkthrough: weeks 1 and 2 in order, then one issue in detail.
set -e
STATE=.demo-state.json.gz
python3 -m crashcat --state $STATE reset
python3 -m crashcat --state $STATE ingest data/reports-week1.txt data/reports-week2.txt --top 8
python3 -m crashcat --state $STATE show ISS-0007 | head -40       # Draft ... already committed: survives a rename
python3 -m crashcat --state $STATE ingest data/reports-week3.txt data/reports-week4.txt --top 8
python3 -m crashcat --state $STATE show ISS-0022 | head -12       # ThemeManager NPE: new, quiet, back, ongoing
rm -f $STATE

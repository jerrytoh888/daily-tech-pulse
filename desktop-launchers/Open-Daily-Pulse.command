#!/bin/bash
DIR="$(cd "$(dirname "$0")/.." && pwd)"
python3 "$DIR/fetch_and_analyze.py" --force
open "$DIR/reports/latest.html"

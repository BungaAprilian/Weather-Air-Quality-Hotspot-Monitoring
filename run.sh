#!/usr/bin/env bash
# Jalankan dashboard + update LIVE otomatis.  Usage: FIRMS_MAP_KEY=xxxx ./run.sh
set -e
cd "$(dirname "$0")"
python -m pip install -q -r requirements.txt
python -m streamlit run app/streamlit_app.py

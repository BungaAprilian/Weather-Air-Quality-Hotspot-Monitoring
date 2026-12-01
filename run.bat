@echo off
REM Jalankan dashboard + update LIVE otomatis. Atur kunci dulu:  set FIRMS_MAP_KEY=xxxx
cd /d "%~dp0"
python -m pip install -q -r requirements.txt
python -m streamlit run app/streamlit_app.py

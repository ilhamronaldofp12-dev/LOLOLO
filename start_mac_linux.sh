#!/usr/bin/env bash
pip3 install -r requirements.txt >/dev/null 2>&1 || true
echo "Menjalankan TA 2028 Local Server di http://localhost:8080 ..."
(sleep 1 && (open http://localhost:8080 || xdg-open http://localhost:8080 || true)) &
python3 server.py

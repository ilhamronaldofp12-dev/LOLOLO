@echo off
echo Memasang dependensi Python jika belum ada...
pip install -r requirements.txt >nul 2>&1
echo Menjalankan TA 2028 Local Server di http://localhost:8080 ...
start http://localhost:8080
python server.py
pause

@echo off
echo [InfraScan AI] Activating virtual environment...
call venv\Scripts\activate

echo [InfraScan AI] Starting Flask server on http://127.0.0.1:8080...
python app.py

pause
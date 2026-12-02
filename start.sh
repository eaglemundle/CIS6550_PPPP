#!/bin/bash

echo "========================================================"
echo "  Starting Local AI Privacy Protector Backend..."
echo "========================================================"

# 1. Check/Create Virtual Environment
if [ ! -d ".venv" ]; then
    echo "[1/4] Creating Python virtual environment..."
    python3 -m venv .venv
fi

# 2. Activate Virtual Environment & Install Dependencies
echo "[2/4] Activating environment and checking dependencies..."
source .venv/bin/activate
pip install -q -r backend/requirements.txt
python -m spacy download en_core_web_sm >/dev/null 2>&1

# 3. Check Ollama & Pull Default Model
echo "[3/4] Checking Ollama and default model (llama3.2:3b)..."
if ! command -v ollama &> /dev/null; then
    echo "[ERROR] Ollama is not installed. Please install it from https://ollama.com"
    exit 1
fi

ollama serve >/dev/null 2>&1 &
sleep 2
ollama pull llama3.2:3b

# 4. Start FastAPI Server
echo "[4/4] Launching Local FastAPI Server at http://localhost:8000 ..."
echo "Keep this terminal open while using the Chrome Extension."
echo "========================================================"
cd backend
uvicorn main:app --host 127.0.0.1 --port 8000

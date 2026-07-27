#!/bin/bash
echo "==========================================="
echo "  Akademik Yazým Asistaný Baþlatýlýyor..."
echo "==========================================="

# Ollama kontrolü
if ! curl -s http://localhost:11434/api/tags > /dev/null 2>&1; then
    echo "??  Ollama çalýþmýyor! Baþlatýlýyor..."
    ollama serve &
    sleep 3
fi

echo "? Ollama aktif"
echo "? Sunucu: http://localhost:8000"
echo ""

python app.py
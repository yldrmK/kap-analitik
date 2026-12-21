#!/usr/bin/env bash
# KAP Analitik sunucu kurulum ve başlatma betiği
# Kullanım: chmod +x baslat.sh && ./baslat.sh

set -euo pipefail

PROJE_DIZINI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJE_DIZINI"

if [ ! -f ".env" ]; then
  cp .env.example .env
  echo ".env dosyası oluşturuldu."
fi
mkdir -p izler

if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
  echo "Docker Compose ile başlatılıyor..."
  docker compose up --build -d
else
  echo "Python sanal ortamı ile başlatılıyor..."
  if [ ! -d ".venv" ]; then
    python3 -m venv .venv
  fi
  .venv/bin/pip install --quiet --upgrade pip
  .venv/bin/pip install --quiet -r requirements.txt
  nohup .venv/bin/python app.py > izler/sunucu.log 2>&1 &
fi

sleep 3
if curl -fsS http://127.0.0.1:8000/saglik; then
  echo ""
  echo "Servis aktif: http://127.0.0.1:8000"
else
  echo "Servis henüz yanıt vermedi, logları kontrol edin."
  exit 1
fi

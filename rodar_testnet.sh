#!/usr/bin/env bash
# Prova na testnet, do zero ao laudo. Uso: ./rodar_testnet.sh   (acompanhar: docker logs -f mesa-testnet)
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p saida
if docker ps --format '{{.Names}}' | grep -qx mesa-testnet; then echo "Já está rodando. Veja: docker logs -f mesa-testnet"; exit 1; fi
docker build -q -t mesa-xrpl . >/dev/null
docker run --rm mesa-xrpl python -m pytest -q testes
docker run --rm -e MESA_TESTNET_URL mesa-xrpl python -m mesa testnet conferir
docker rm mesa-testnet >/dev/null 2>&1 || true
docker run -d --name mesa-testnet -e MESA_TESTNET_URL -v "$PWD/saida:/app/saida" -v "$PWD/dados:/app/dados" mesa-xrpl sh -c '
  rm -f saida/laudo_testnet.json saida/diario_testnet.jsonl saida/resultado_testnet.zip
  { python -u -m mesa testnet preparar && python -u -m mesa testnet rodar; echo "--- liquidez (só leitura)"; python -u -m mesa lp medir; } 2>&1 | tee saida/testnet.log
  python empacotar.py' >/dev/null
echo "Rodando em segundo plano, pode fechar o terminal. Acompanhe com: docker logs -f mesa-testnet"
echo "No fim aparece saida/resultado_testnet.zip"

#!/usr/bin/env bash
# Mesa da Noite em papel, sem parar. Painel só na própria VPS: http://127.0.0.1:8088
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p saida/noite
docker build -q -t mesa-xrpl . >/dev/null
docker run --rm mesa-xrpl python -m pytest -q testes
docker rm -f mesa-noite >/dev/null 2>&1 || true
# o servidor enxerga só saida/noite: as sementes de teste ficam em saida/, fora do alcance
docker run -d --name mesa-noite --restart unless-stopped -p 127.0.0.1:8088:8088 -v "$PWD/saida:/app/saida" mesa-xrpl sh -c '
  python -m http.server 8088 -d saida/noite >/dev/null 2>&1 & exec python -u -m mesa noite vivo' >/dev/null
echo "Rodando em papel. Acompanhe: docker logs -f mesa-noite"

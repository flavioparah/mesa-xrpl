#!/bin/sh
# Painel e mesa no mesmo contêiner. O servidor só enxerga saida/noite.
mkdir -p saida/noite
python -m http.server 8088 -d saida/noite >/dev/null 2>&1 &
exec python -u -m mesa noite vivo

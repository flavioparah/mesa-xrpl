#!/bin/sh
# Painel e mesa no mesmo contêiner. O servidor só enxerga saida/noite.
mkdir -p saida/noite
python -m http.server 8088 -d saida/noite >/dev/null 2>&1 &
# Mesa 2 em processo à parte: se cair, volta sozinha, e a Mesa 1 não sente.
(while true; do nice -n 5 python -u -m mesa noite dupla; sleep 30; done) &
# Mesa 3, a dos picos: mesmo esquema.
(while true; do nice -n 5 python -u -m mesa noite picos; sleep 30; done) &
exec python -u -m mesa noite vivo

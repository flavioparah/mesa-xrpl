"""Placar das mesas: todas valem US$ 1.000 no momento em que a mais nova começou, junto com o XRP parado."""
import json
import os

from .noite import XRP


def linhas(arq):
    return [json.loads(x) for x in arq.read_text().splitlines()] if arq.exists() else []


def placar(saida, vigia=None):
    um, dois, tres = (linhas(saida / p / "noite_diario.jsonl") for p in ("", "mesa2", "mesa3")); arq = saida / "noite/placar.json"
    if vigia is None:
        try: vigia = json.loads(arq.read_text())["vigia"]
        except (OSError, ValueError, KeyError): vigia = 0.0
    X = dict(vigia=vigia, ts=[], m1=[], m2=[], xrp=[]) | (dict(m3=[]) if tres else {})
    if dois:
        t0 = max(dois[0]["t"], tres[0]["t"] if tres else 0)
        series = dict(m1=[(r["t"], r["patrimonio"]) for r in um], m2=[(r["t"], r["patrimonio"]) for r in dois], xrp=sorted((r["t"], r["precos"][XRP]) for r in dois + tres if XRP in r["precos"]))
        if tres: series["m3"] = [(r["t"], r["patrimonio"]) for r in tres]
        ts = sorted({r["t"] for r in dois + tres if r["t"] >= t0} | {t0}); salto = len(ts) // 400 + 1
        ts = [t for n, t in enumerate(ts) if n % salto == 0 or n == len(ts) - 1]; X["ts"] = ts
        for k, S in series.items():
            j, v, base = 0, S[0][1] if S else 1000.0, None
            for t in ts:
                while j < len(S) and S[j][0] <= t: v = S[j][1]; j += 1
                base = base or v; X[k].append(round(1000 * v / base, 2))
    tmp = arq.with_name(f"placar.{os.getpid()}.tmp"); tmp.write_text(json.dumps(X)); tmp.replace(arq)

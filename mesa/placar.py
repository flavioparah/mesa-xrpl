"""Placar das mesas: todas valem US$ 1.000 no momento em que a mais nova começou, junto com o XRP parado."""
import json
import os

from .noite import XRP
from .pronta import pronta


def linhas(arq):
    return [json.loads(x) for x in arq.read_text().splitlines()] if arq.exists() else []


def dose(L, t0=0, preco=lambda r: r["precos"].get(XRP)):
    """US$ 1.000 com a mesma fração média em XRP, comprada no começo e parada. É a comparação justa: mesmo risco, zero decisão."""
    L = [r for r in L if r["t"] >= t0]; P = [x for x in map(preco, L) if x]
    if len(L) < 2 or not P: return 1000.0
    f = sum(sum(p["vale"] for p in a.get("pos", {}).values()) / a["patrimonio"] * (b["t"] - a["t"]) for a, b in zip(L, L[1:])) / (L[-1]["t"] - L[0]["t"])
    return 1000 * (1 + f * (P[-1] / P[0] - 1))


SORTE_MIN, SORTE_TIRA = 30, 3                    # escolhidos em 31/12/2026, antes de olhar o resultado


def sorte(arq):
    """Quanto sobra do lucro das apostas encerradas sem as 3 melhores. Só informa: não decide compra, venda nem julgamento."""
    try: g = [float(f["ganho"]) for f in json.loads(arq.read_text())["fechados"]]
    except (OSError, ValueError, KeyError, TypeError): return None
    t = sum(g); melhores = sorted((x for x in g if x > 0), reverse=True)[:SORTE_TIRA]
    return dict(n=len(g), min=SORTE_MIN, lucro=round(t, 2), sem=round(t - sum(melhores), 2))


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
        S = series["xrp"]; em = lambda r: next((p for t, p in reversed(S) if t <= r["t"]), S[0][1])
        X["dose"] = {k: round(dose(L, t0, em), 2) for k, L in dict(m1=um, m2=dois, m3=tres).items() if L}
    X["sorte"] = {k: x for k, p in dict(m1="", m2="mesa2", m3="mesa3").items() if (x := sorte(saida / p / "noite_estado.json"))}
    try: X["pronta"] = pronta(saida, X, dict(m1=um, m2=dois, m3=tres))
    except Exception as ex: print(f"placar: sem a avaliação para dinheiro real ({type(ex).__name__}: {ex})", flush=True)      # nunca derruba o placar
    tmp = arq.with_name(f"placar.{os.getpid()}.tmp"); tmp.write_text(json.dumps(X)); tmp.replace(arq)

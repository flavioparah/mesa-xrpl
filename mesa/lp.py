"""Outra linha: ser provedor de liquidez (LP) no pool XRP/RLUSD e receber taxas.
Este módulo só estuda. Não assina nada, não conhece carteira e não abre a mainnet.

Como se mede a renda sem adivinhar volume: cada LP token vale uma fatia de raiz(XRP x RLUSD). Troca sem taxa não muda
essa raiz e depósito proporcional também não. O que faz a raiz por LP token crescer é a renda do pool (taxas e leilão)."""
import csv
import json
import math
import time
import urllib.request
from datetime import date, datetime, timezone

from .validacao import RAIZ, dados, metricas

FOTOS = RAIZ / "dados/pool_fotos.csv"            # data, ledger, xrp, rlusd, lp, taxa
NASCEU = "2025-01-30"                            # criação do pool: raiz por LP token = 1 por definição do protocolo
VIDA = (NASCEU, "2026-12-16")
INEDITO = ("2026-05-24", "2026-12-16")           # o mesmo da mesa
PASSADO = ("2023-01-01", "2026-05-23")           # antes do pool existir: só comparação, não entra nos critérios
TAXA, BANDA = 0.00315, 0.07                      # taxa atual do pool; banda igual à da mesa

# Escritos antes da primeira rodada. Quatro vêm iguais do laudo da mesa. "Sorte" e "custos" não se aplicam a quem não
# escolhe datas, e deram lugar às duas perguntas que decidem se vale ser LP.
CRITERIOS = {
    "lucro": "Ganha dinheiro em dólar na vida do pool",
    "queda": "Queda máxima de até 30%",
    "segurar": "Retorno por risco (Sharpe) melhor que só segurar XRP",
    "metade": "Rende mais que ficar meio a meio fora do pool, reequilibrando",
    "folga": "Continua rendendo mais mesmo com metade da renda de taxas",
    "inedito": "Lucro no período inédito",
}


def trecho(periodo):
    D, P = dados()
    return P[D.index(periodo[0]):D.index(periodo[1]) + 1]


def curva_lp(P, renda, taxa=TAXA):
    """renda: taxa anual contínua. Entra com dólar (troca metade por XRP) e no fim sai do mesmo jeito.
    Valor do LP em produto constante: raiz do preço, vezes o crescimento da raiz por LP token."""
    c = [(1 - taxa / 2) * math.sqrt(p / P[0]) * math.exp(renda * i / 365) for i, p in enumerate(P)]
    return [1.0] + c[1:-1] + [c[-1] * (1 - taxa / 2)]


def curva_metade(P, taxa=TAXA, banda=BANDA):
    """Metade XRP, metade dólar na carteira, reequilibrando quando sai da banda e pagando a taxa do pool."""
    usd, x, c = 0.5, 0.5 * (1 - taxa) / P[0], [1.0]
    for p in P[1:]:
        v = usd + x * p
        if abs(x * p / v - 0.5) >= banda:
            d = x * p - v / 2                                  # positivo: vende XRP
            x -= d / p; usd += d * (1 - taxa) if d > 0 else d * (1 + taxa)
        c.append(usd + x * p)
    c[-1] -= x * P[-1] * taxa
    return c


def curva_parada(P, taxa=TAXA):
    """Compra metade em XRP e não mexe mais. Entrou depois da primeira rodada, só como informação, fora dos critérios."""
    c = [1.0] + [0.5 + 0.5 * (1 - taxa) * p / P[0] for p in P[1:]]
    c[-1] -= 0.5 * (1 - taxa) * P[-1] / P[0] * taxa
    return c


def fotos():
    with open(FOTOS) as f:
        return [dict(data=r["data"], **{k: float(r[k]) for k in ("xrp", "rlusd", "lp", "taxa")}) for r in csv.DictReader(f)]


def por_lp(f):
    return math.sqrt(f["xrp"] * 1e6 * f["rlusd"]) / f["lp"]    # o protocolo conta o XRP em gotas


def anos(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days / 365


def renda_medida(F):
    u = F[-1]
    return math.log(por_lp(u)) / anos(NASCEU, u["data"])


def renda_minima(P, alvo):
    """Menor renda anual em que alvo(curva) é verdadeiro. Devolve None se nem 500% ao ano resolve."""
    lo, hi = 0.0, 5.0
    if alvo(curva_lp(P, lo)): return 0.0
    if not alvo(curva_lp(P, hi)): return None
    for _ in range(40):
        m = (lo + hi) / 2
        lo, hi = (lo, m) if alvo(curva_lp(P, m)) else (m, hi)
    return hi


def laudo():
    F = fotos(); r = renda_medida(F); V, N = trecho(VIDA), trecho(INEDITO)
    q = lambda P, y: dict(lp=metricas(curva_lp(P, y)), metade=metricas(curva_metade(P)),
                       parada=metricas(curva_parada(P)), segurar=metricas(P))
    v, n = q(V, r), q(N, r); meio = metricas(curva_lp(V, r / 2)); mt = v["metade"]["retorno"]; sh = v["segurar"]["sharpe"]
    ret = lambda c: c[-1] / c[0] - 1
    passou = {"lucro": v["lp"]["retorno"] > 0, "queda": v["lp"]["queda"] <= 0.30, "segurar": v["lp"]["sharpe"] > sh,
              "metade": v["lp"]["retorno"] > mt, "folga": meio["retorno"] > mt, "inedito": n["lp"]["retorno"] > 0}
    minimo = {"lucro": renda_minima(V, lambda c: ret(c) > 0), "queda": renda_minima(V, lambda c: metricas(c)["queda"] <= .3),
              "segurar": renda_minima(V, lambda c: metricas(c)["sharpe"] > sh), "metade": renda_minima(V, lambda c: ret(c) > mt),
              "inedito": renda_minima(N, lambda c: ret(c) > 0)}
    if minimo["metade"] is not None: minimo["folga"] = 2 * minimo["metade"]
    lr = [math.log(b / a) for a, b in zip(V, V[1:])]; m = sum(lr) / len(lr)
    return dict(renda_anual=r, crescimento_por_lp=por_lp(F[-1]) - 1, fotos=len(F), ultima_foto=F[-1], periodo=VIDA,
                preco=[V[0], V[-1]], vida=v, inedito=n, metade_da_renda=meio,
                custo_do_pool_ao_ano=sum((x - m) ** 2 for x in lr) / len(lr) * 365 / 8,
                antes_do_pool=q(trecho(PASSADO), r), renda_minima=minimo,
                criterios={k: dict(texto=CRITERIOS[k], passou=bool(x)) for k, x in passou.items()}, aprovado=all(passou.values()))


# ---------- leitura do pool real: só consultas, sem carteira ----------
LEITURA = "https://s2.ripple.com:51234"          # servidor público com histórico completo
RLUSD = dict(currency="524C555344000000000000000000000000000000", issuer="rMxCKbEDwqr76QuheSUMdEGf4B9xJ8m5De")


def perguntar(metodo, esperas=(2, 5, 15, 40), **p):
    req = urllib.request.Request(LEITURA, json.dumps(dict(method=metodo, params=[p])).encode(),
                                 {"Content-Type": "application/json", "User-Agent": "mesa-xrpl"})
    for espera in (*esperas, None):
        try:
            r = json.load(urllib.request.urlopen(req, timeout=30))["result"]
            if r.get("error") not in ("tooBusy", "slowDown"):
                return r
            erro = RuntimeError(r["error"])
        except (OSError, ValueError) as ex:
            erro = ex
        if espera is None:
            raise RuntimeError(f"{LEITURA} não respondeu: {erro}")
        time.sleep(espera)


def foto(ledger):
    r = perguntar("amm_info", asset=dict(currency="XRP"), asset2=RLUSD, ledger_index=ledger)
    if r.get("error") in ("actNotFound", "ammNotFound"):
        return None                               # o pool ainda não existia
    if "amm" not in r:
        raise RuntimeError(f"resposta inesperada no ledger {ledger}: {r.get('error_message') or r.get('error')}")
    a = r["amm"]; x, y = a["amount"], a["amount2"]
    if isinstance(x, dict): x, y = y, x
    h = perguntar("ledger", ledger_index=ledger)["ledger"]["close_time"] + 946684800
    return dict(data=datetime.fromtimestamp(h, timezone.utc).strftime("%Y-%m-%d"), ledger=ledger, xrp=int(x) / 1e6,
                rlusd=float(y["value"]), lp=float(a["lp_token"]["value"]), taxa=a["trading_fee"] / 1e5)


def medir(dias=7.0):
    """Fotografa o pool de trás para a frente até a criação. Leva alguns minutos."""
    n = perguntar("ledger", ledger_index="validated")["ledger_index"]; n, L = int(n), []
    while (f := foto(n)):
        L.append(f); print(f["data"], f"cresceu {por_lp(f) - 1:.2%} por LP token", flush=True)
        if f["data"] <= NASCEU: break
        seg = (datetime.fromisoformat(L[0]["data"]) - datetime.fromisoformat(f["data"])).total_seconds()
        ritmo = seg / (L[0]["ledger"] - n) if seg > 10 * 86400 else 3.88
        n -= int(dias * 86400 / ritmo); time.sleep(0.5)
    if not L:
        raise RuntimeError("não achei o pool")
    with FOTOS.open("w", newline="") as a:
        w = csv.DictWriter(a, ["data", "ledger", "xrp", "rlusd", "lp", "taxa"], lineterminator="\n"); w.writeheader(); w.writerows(reversed(L))

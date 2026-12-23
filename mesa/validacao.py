"""Backtest e laudo. Os critérios foram escritos antes de olhar os resultados."""
import csv
import json
import math
import random
import statistics as st
from pathlib import Path

from .mesa import Mesa
from .agentes import Chefe, Tendencia, Reversao, Rebalanceador
from .simulador import PoolSimulado

RAIZ = Path(__file__).resolve().parent.parent
PERIODOS = {"validacao": ("2023-01-01", "2026-05-23"), "inedito": ("2026-05-24", "2026-12-16")}
CRITERIOS = {
    "lucro": "Ganha dinheiro depois dos custos na validação",
    "queda": "Queda máxima de até 30% na validação",
    "segurar": "Retorno por risco (Sharpe) melhor que só segurar XRP",
    "sorte": "Melhor que 95% das versões com as mesmas apostas em datas trocadas",
    "custos": "Continua no lucro com o dobro da taxa",
    "inedito": "Lucro no período inédito",
}


def dados():
    with open(RAIZ / "dados/xrp_diario.csv") as f:
        L = list(csv.DictReader(f))
    return [x["data"] for x in L], [float(x["preco"]) for x in L]


def metricas(curva):
    r = [b / a - 1 for a, b in zip(curva, curva[1:])]
    pico, queda = curva[0], 0.0
    for v in curva:
        pico = max(pico, v); queda = max(queda, 1 - v / pico)
    dp = st.pstdev(r)
    return dict(retorno=curva[-1] / curva[0] - 1, queda=queda,
                sharpe=st.fmean(r) / dp * math.sqrt(365) if dp else 0.0)


def rodar(periodo, taxa=0.003, agentes=None, alvos=None, aquecer=120):
    D, P = dados()
    a, b = D.index(periodo[0]), D.index(periodo[1])
    praca = PoolSimulado(taxa=taxa); m = Mesa(praca, Chefe(agentes))
    for i in range(a - aquecer, a):                 # os pesos do Chefe aquecem só com o passado
        m.chefe.decidir(P[i - 119:i])
    for i in range(a, b + 1):                       # decide com dados até ontem, executa no preço de hoje
        praca.mercado(P[i])
        m.volta(D[i], P[i - 119:i], None if alvos is None else alvos[i - a])
    curva = [x["patrimonio"] for x in m.diario]
    ordens = [x for x in m.diario if x.get("usd")]
    return dict(metricas(curva), ordens=len(ordens), custos=sum(x["custo"] for x in ordens),
                vetos=sum(x["acao"] == "vetada" for x in m.diario),
                travas=sum("travar" in (x["aviso"] or "") for x in m.diario),
                exposicao=st.fmean(x["exposicao"] for x in m.diario)), m.diario


def segurar(periodo):
    D, P = dados()
    return metricas(P[D.index(periodo[0]):D.index(periodo[1]) + 1])


def laudo(sorteios=500, semente=7):
    V, N = PERIODOS["validacao"], PERIODOS["inedito"]
    val, diario = rodar(V); ine, diario_ine = rodar(N)
    dobro, _ = rodar(V, taxa=0.006)
    # Mesmas apostas, datas trocadas: se a mesa não ganha disso, o acerto foi sorte.
    alvos = [x["alvo"] if not x["trava"] else None for x in diario]
    ult = 0.0
    for i, x in enumerate(alvos):
        ult = alvos[i] = ult if x is None else x
    rnd = random.Random(semente); n = len(alvos)
    sorte = sorted(rodar(V, alvos=alvos[k:] + alvos[:k])[0]["sharpe"] for k in (rnd.randrange(30, n - 30) for _ in range(sorteios)))
    pct = sum(s < val["sharpe"] for s in sorte) / sorteios
    hv, hi = segurar(V), segurar(N)
    passou = {"lucro": val["retorno"] > 0, "queda": val["queda"] <= 0.30, "segurar": val["sharpe"] > hv["sharpe"],
              "sorte": pct >= 0.95, "custos": dobro["retorno"] > 0, "inedito": ine["retorno"] > 0}
    solo = {}
    for ag in (Tendencia, Reversao, Rebalanceador):
        solo[ag.nome] = {k: rodar(p, agentes=[ag()])[0] for k, p in PERIODOS.items()}
    R = dict(periodos=PERIODOS, validacao=val, inedito=ine, segurar=dict(validacao=hv, inedito=hi), taxa_dobrada=dobro,
             sorte=dict(percentil=pct, mediana=sorte[len(sorte) // 2], sorteios=sorteios), agentes=solo,
             criterios={k: dict(texto=CRITERIOS[k], passou=v) for k, v in passou.items()}, aprovado=all(passou.values()))
    (RAIZ / "saida").mkdir(exist_ok=True)
    (RAIZ / "saida/laudo_backtest.json").write_text(json.dumps(R, ensure_ascii=False, indent=1))
    for nome, d in (("validacao", diario), ("inedito", diario_ine)):
        (RAIZ / f"saida/diario_{nome}.jsonl").write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in d))
    return R

"""Exame da Mesa 3 com o passado: as mesmas regras e a mesma execução, em velas reais de 15 minutos do pool XRP/RLUSD.
Critérios escritos antes de ver qualquer resultado, e julgados no caso rígido (a ordem só vale se o preço passar dela pela taxa do pool).
O caso otimista (basta encostar) aparece ao lado: se até ele perde, a estratégia não se salva por detalhe de execução. Não serve para ajustar regra: serve para reprovar."""
import csv
import random
import statistics as st
import time

from . import noite as N
from .noite_dois import gravar
from .picos import V15, VERSAO, MesaPicos, RegrasPicos, faixa

DIAS = 180
CRITERIOS = {
    "amostra": "Pelo menos 100 apostas encerradas",
    "lucro": "Termina com lucro",
    "faixa": "O lucro médio por aposta fica acima de zero mesmo descontando a sorte (faixa de 90%)",
    "dose": "Rende mais que a mesma quantia parada em XRP",
    "sorteio": "Melhor que 95% das entradas em horários sorteados",
    "metades": "Dá lucro na primeira e na segunda metade do período",
}


def baixar(casa, dias=DIAS, pausa=8):
    arq = casa / "historico_15m.csv"; D = {}; antes = int(time.time()); fim = antes - dias * 86400
    while antes > fim:
        L = N.baixar(f"{N.GT}/pools/{N.POOL_XRP}/ohlcv/minute?aggregate=15&limit=1000&token=quote&before_timestamp={antes}")["data"]["attributes"]["ohlcv_list"]
        novas = [x for x in L if x[0] not in D and x[0] + V15 <= time.time()]
        if not novas: break
        D.update({x[0]: x for x in novas}); antes = min(x[0] for x in novas); time.sleep(pausa)
    with arq.open("w", newline="") as f: csv.writer(f).writerows(D[t] for t in sorted(D))
    return ler(arq)


def ler(arq):
    with arq.open() as f: D = {int(float(r[0])): [float(x) for x in r[1:]] for r in csv.reader(f)}
    S = []
    for t in range(min(D), max(D) + 1, V15): S.append([t, *D[t]] if t in D else [t, *[S[-1][4]] * 4, 0.0])
    return S


def rodar(V, taxa=0.00315, passar=None):
    """Aqui a mesa não para em 100 apostas nem na perda de 15%: o exame usa o período inteiro."""
    m = MesaPicos(RegrasPicos(meta=10**9, ruina=1.0), taxa, passar); curva, expo = [], []
    for i in range(97, len(V)):
        m.passo(V[i - 97:i + 1]); v = m.patrimonio(); curva.append(v); expo.append(1 - m.caixa / v)
    return m, curva, expo


def saida_sorteada(V, i, c, taxa):
    """Compra no fechamento da vela i, sem taxa, e sai pelas mesmas regras. Devolve o ganho em fração."""
    e = V[i][4]; alvo, corte = e * (1 + c.alvo), e * (1 - c.corte)
    for k in range(i + 1, len(V)):
        _, _, al, ba, fe, _ = V[k]
        if ba <= corte: return min(corte, fe) / e * (1 - taxa) - 1
        if al >= alvo / (1 - taxa): return c.alvo
        if (k - i) * V15 >= c.prazo: return fe / e * (1 - taxa) - 1
    return V[-1][4] / e * (1 - taxa) - 1


def laudo(V, taxa=0.00315, sorteios=1000, semente=11):
    m, curva, expo = rodar(V, taxa); F = m.fechados; g = [f["ganho"] for f in F]; n = len(g); meio = V[97 + len(curva) // 2][0]
    xrp = V[-1][4] / V[97][4] - 1; f = st.fmean(expo); dose = 1000 * (1 + f * xrp); fx = faixa(g); topo, queda = 1000.0, 0.0
    for v in curva: topo = max(topo, v); queda = max(queda, 1 - v / topo)
    frac = [a["ganho"] / c["usd"] for a, c in zip(F, [o for o in m.feitos if o["lado"] == "compra"])]; r = random.Random(semente)
    pct = sum(st.fmean(saida_sorteada(V, r.randrange(97, len(V) - 1), m.regras, taxa) for _ in range(n)) < st.fmean(frac) for _ in range(sorteios)) / sorteios if n else 0
    passou = dict(amostra=n >= 100, lucro=curva[-1] > 1000, faixa=bool(fx and fx[0] > 0), dose=curva[-1] > dose, sorteio=pct >= .95,
                  metades=sum(x["ganho"] for x in F if x["t"] <= meio) > 0 and sum(x["ganho"] for x in F if x["t"] > meio) > 0)
    por = {k: sum(x["motivo"] == k for x in F) for k in ("alvo", "corte", "prazo")}
    o, co, _ = rodar(V, taxa, 0.0)
    return dict(otimista=dict(final=round(co[-1], 2), apostas=len(o.fechados), ganhas=sum(x["ganho"] > 0 for x in o.fechados)), versao=VERSAO, feito=int(time.time()), de=V[97][0], ate=V[-1][0], dias=round((V[-1][0] - V[97][0]) / 86400), final=round(curva[-1], 2), apostas=n, ganhas=sum(x > 0 for x in g), saidas=por,
                media=round(st.fmean(g), 2) if g else None, faixa=[round(x, 2) for x in fx] if fx else None, queda=round(queda, 4), xrp=round(1000 * (1 + xrp), 2), dose=round(dose, 2), exposicao=round(f, 3),
                sorteio=round(pct, 3), criterios=[[CRITERIOS[k], bool(v)] for k, v in passou.items()], aprovado=all(passou.values()))


def principal(casa):
    try:
        V = baixar(casa); L = laudo(V); gravar(casa / "laudo.json", L)
        print(f"mesa 3, exame do passado: {L['dias']} dias, {L['apostas']} apostas, US$ {L['final']}, {'aprovada' if L['aprovado'] else 'reprovada'}", flush=True)
    except Exception as ex:
        print(f"mesa 3, exame do passado não terminou: {type(ex).__name__}: {ex}", flush=True)

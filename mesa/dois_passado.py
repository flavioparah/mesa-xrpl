"""Exame das Mesas 1 e 2 com o passado: as mesmas regras em velas reais de 4 horas das moedas do XRP Ledger.
Critérios escritos em 02/01/2027, antes de ver qualquer resultado, e julgados no caso rígido (o Freio vende se a mínima da vela tocar o limite).
No caso otimista o Freio só olha o fechamento. Não serve para ajustar regra: serve para reprovar.

O que favorece a mesa, e não dá para tirar: a lista sai dos pools mais negociados de HOJE, então moeda que morreu no caminho não entra, e moeda que
acabou de disparar entra. Emissor e taxa também são os de hoje. A liquidez antiga é estimada pelo preço, sem depósitos nem saques."""
import json
import random
import statistics as st
import time
import urllib.parse

from . import noite as N
from .noite import HIST, VELA, XRP, Noite
from .noite_dois import MesaDois, gravar, ler
from .picos import faixa

VERSAO = 1
PAGINAS = 3                                      # 60 pools mais negociados
LISTA = 12                                       # por reunião, como na leitura ao vivo
CRITERIOS = {
    "amostra": "Pelo menos 30 apostas encerradas",
    "lucro": "Termina com lucro",
    "faixa": "O lucro médio por aposta fica acima de zero mesmo descontando a sorte (faixa de 90%)",
    "dose": "Rende mais que a mesma quantia parada em XRP",
    "sorteio": "Melhor que 95% das compras em moedas e horários sorteados",
    "metades": "Dá lucro na primeira e na segunda metade do período",
    "custos": "Continua no lucro com o dobro das taxas",
    "melhores": "Continua no lucro sem as 3 melhores apostas",
}


def baixar(casa, extras=(), pausa=9):
    """Uma consulta por moeda, guardada em disco: se o servidor reiniciar no meio, continua de onde parou."""
    arq = casa / "historico_4h.json"; H = ler(arq) or {}
    if H.get("versao") != VERSAO:
        P = {}
        for p in range(1, PAGINAS + 1):
            P.update({x["attributes"]["address"]: x["attributes"] for x in N.baixar(f"{N.GT}/pools?page={p}&sort=h24_volume_usd_desc")["data"]}); time.sleep(pausa)
        falta = [a for a in dict.fromkeys([N.POOL_XRP, *extras]) if a != XRP and a not in P]
        for k in range(0, len(falta), 20):
            P.update({x["attributes"]["address"]: x["attributes"] for x in N.baixar(f"{N.GT}/pools/multi/{','.join(falta[k:k + 20])}")["data"]}); time.sleep(pausa)
        bons = [a for a in P if a.endswith("_XRP") and N.moeda(a.split(".")[0]) not in N.ESTAVEIS]
        H = dict(versao=VERSAO, ate=int(time.time() // VELA * VELA), M={},
                 fila={k: dict(liq=float(P[a]["reserve_in_usd"] or 0), nasceu=P[a]["pool_created_at"]) for k, a in ((XRP, N.POOL_XRP), *((a, a) for a in bons)) if a in P})
        gravar(arq, H)
    for k, f in H["fila"].items():
        if k in H["M"]: continue
        pool = N.POOL_XRP if k == XRP else k; cod, resto = pool.split(".", 1); emissor = resto[:-4]; time.sleep(pausa)
        try: L = N.baixar(f"{N.GT}/pools/{urllib.parse.quote(pool, safe='._')}/ohlcv/hour?aggregate=4&limit=1000{'&token=quote' if k == XRP else ''}&before_timestamp={H['ate']}", (20, 60))["data"]["attributes"]["ohlcv_list"]
        except RuntimeError as ex: print(f"exame da mesa 2: {N.moeda(cod)} ficou de fora ({ex})", flush=True); L = []
        H["M"][k] = dict(nome=XRP if k == XRP else N.moeda(cod), liq=f["liq"], nasceu=time.mktime(time.strptime(f["nasceu"], "%Y-%m-%dT%H:%M:%SZ")), taxa=N.taxa_amm(cod, emissor) if L else None,
                         risco="" if k == XRP or not L else N.risco_emissor(emissor), L=sorted([int(x[0]), *map(float, x[2:6])] for x in L if x[0] + VELA <= H["ate"]))      # início, máxima, mínima, fechamento, volume
        gravar(arq, H)
    return H


def alinhar(H):
    """Todas as moedas na mesma régua de 4 horas. Vela sem negócio repete o preço, com volume zero."""
    V = {k: m for k, m in H["M"].items() if m["L"]}; t0 = V[XRP]["L"][0][0]; n = (V[XRP]["L"][-1][0] - t0) // VELA + 1; S = {}
    for k, m in V.items():
        D = {x[0]: x for x in m["L"]}; c, h, b, v = [], [], [], []; ult = None
        for i in range(n):
            x = D.get(t0 + i * VELA)
            if x: ult = x[3]
            c.append(ult); h.append(x[1] if x else ult); b.append(x[2] if x else ult); v.append(x[4] if x else 0.0)
        if c[-1] is None: continue
        S[k] = dict(m, c=c, h=h, b=b, v=v, ini=next(i for i, p in enumerate(c) if p is not None))
    return t0, n, S


def liquidez(S, k, i):
    """Pool de produto constante sem depósito nem saque: o valor em dólar anda com a raiz dos dois preços."""
    m, x = S[k], S[XRP]; r = x["c"][i] / x["c"][-1]
    return m["liq"] * (r if k == XRP else r * m["c"][i] / m["c"][-1]) ** .5


def olhada(S, t0, i, presos=(), vezes=1.0):
    """O que a mesa veria na reunião da vela i: XRP, o que ela tem e as 12 moedas mais negociadas nas 24 horas anteriores."""
    vivas = [k for k in S if k != XRP and i - S[k]["ini"] >= 2]; vivas.sort(key=lambda k: -sum(S[k]["v"][max(0, i - 5):i + 1])); M = {}
    for k in dict.fromkeys([XRP, *presos, *vivas[:LISTA]]):
        m = S[k]; a = max(m["ini"], i - HIST - 9)
        M[k] = dict(c=m["c"][a:i + 1], v=m["v"][a:i + 1], liq=liquidez(S, k, i), idade=(t0 + (i + 1) * VELA - m["nasceu"]) / 86400, taxa=(m["taxa"] or .01) * vezes, risco=m["risco"], nome=m["nome"])
    return M


def vigiar(m, S, i, t, vezes):
    """O plantão entre reuniões: vende no limite, ou no fechamento se ele for pior. O topo só sobe depois, para não usar a máxima da própria vela."""
    c = m.regras
    for k in list(m.pos):
        p, q = m.pos[k], S[k]; limite = max(p["entrada"] * (1 - c.perda), p["topo"] * (1 - c.recuo))
        if q["b"][i] <= limite: m.vender(t, k, dict(c=[min(limite, q["c"][i])], liq=liquidez(S, k, i), taxa=(q["taxa"] or .01) * vezes), 1, "freio")
        else: p["topo"] = max(p["topo"], q["h"][i])


def rodar(S, t0, n, classe=MesaDois, rigido=True, vezes=1.0):
    m = classe(); curva, expo = [], []
    for i in range(HIST + 1, n):
        t = t0 + (i + 1) * VELA
        if rigido: m.eventos = []; vigiar(m, S, i, t, vezes)
        r = m.volta(t, olhada(S, t0, i, tuple(m.pos), vezes)); curva.append(r["patrimonio"]); expo.append(1 - r["caixa"] / r["patrimonio"])
    return m, curva, expo


def sorteada(S, t0, n, r, classe=MesaDois, rigido=True):
    """Compra uma moeda qualquer que o Perito aceitaria, em hora qualquer, e sai pelas mesmas regras. Devolve o ganho em fração."""
    for _ in range(200):
        i = r.randrange(HIST + 1, n - 1); M = olhada(S, t0, i); m = classe(); ok = [k for k, x in M.items() if (classe is Noite or k == XRP or m.viva(x)) and not m.perito(x)]
        if ok: break
    else: return 0.0
    k = r.choice(ok); m.comprar(t0 + (i + 1) * VELA, k, M[k], 100.0)
    for j in range(i + 1, n):
        t = t0 + (j + 1) * VELA; m.eventos = []
        if rigido: vigiar(m, S, j, t, 1.0)
        if k in m.pos: m.saidas(t, {k: dict(c=[S[k]["c"][j]], liq=liquidez(S, k, j), taxa=S[k]["taxa"] or .01)})
        if k not in m.pos: return m.fechados[0]["ganho"] / 100
    return (m.caixa - 1000 + m.pos[k]["qtd"] * S[k]["c"][-1]) / 100


def resumo(m, curva): return dict(final=round(curva[-1], 2), apostas=len(m.fechados), ganhas=sum(f["ganho"] > 0 for f in m.fechados))


def laudo(H, sorteios=300, semente=11, classe=MesaDois):
    """A Mesa 1 não tem plantão: o Freio dela só olha o preço na reunião, então não há caso rígido nem otimista."""
    duas = classe is MesaDois; t0, n, S = alinhar(H); m, curva, expo = rodar(S, t0, n, classe, duas); F = m.fechados; g = [f["ganho"] for f in F]; x = S[XRP]["c"]; a = HIST + 1
    meio = t0 + (a + len(curva) // 2) * VELA; f = st.fmean(expo); xrp = x[-1] / x[a] - 1; dose = 1000 * (1 + f * xrp); fx = faixa(g); topo, queda = 1000.0, 0.0
    for v in curva: topo = max(topo, v); queda = max(queda, 1 - v / topo)
    r = random.Random(semente); real = st.fmean(y["ganho"] / y["posto"] for y in F) if F else 0
    banco = [sorteada(S, t0, n, r, classe, duas) for _ in range(3000 if sorteios >= 300 else 200)] if F else []
    pct = sum(st.fmean(r.choices(banco, k=len(F))) < real for _ in range(sorteios * 10)) / (sorteios * 10) if F else 0
    dobro = resumo(*rodar(S, t0, n, classe, duas, 2.0)[:2]); oti = resumo(*rodar(S, t0, n, rigido=False)[:2]) if duas else None; um = resumo(*rodar(S, t0, n, Noite, rigido=False)[:2]) if duas else None
    sem3 = curva[-1] - sum(sorted((v for v in g if v > 0), reverse=True)[:3]); nome = lambda k: S[k]["nome"]
    passou = dict(amostra=len(F) >= 30, lucro=curva[-1] > 1000, faixa=bool(fx and fx[0] > 0), dose=curva[-1] > dose, sorteio=pct >= .95,
                  metades=sum(y["ganho"] for y in F if y["fim"] <= meio) > 0 and sum(y["ganho"] for y in F if y["fim"] > meio) > 0, custos=dobro["final"] > 1000, melhores=sem3 > 1000)
    return dict(versao=VERSAO, feito=int(time.time()), de=t0 + (a + 1) * VELA, ate=t0 + n * VELA, moedas=len(S), **resumo(m, curva), otimista=oti, dobro=dobro, mesa1=um, aberto=round(curva[-1] - 1000 - sum(g), 2), sem3=round(sem3, 2), media=round(st.fmean(g), 2) if g else None,
                faixa=[round(v, 2) for v in fx] if fx else None, queda=round(queda, 4), xrp=round(1000 * (1 + xrp), 2), dose=round(dose, 2), exposicao=round(f, 3), sorteio=round(pct, 3), sorteado=round(100 * st.fmean(banco), 2) if banco else None,
                maiores=[[nome(y["token"]), round(y["ganho"], 2)] for y in sorted(F, key=lambda y: -y["ganho"])[:5]], criterios=[[CRITERIOS[k], bool(v)] for k, v in passou.items()], aprovado=all(passou.values()))


def faltam(saida):
    """Que mesas ainda não fizeram esta versão do exame."""
    return [(k, c, a) for k, c, a in (("mesa 2", MesaDois, saida / "mesa2/laudo.json"), ("mesa 1", Noite, saida / "laudo_passado.json")) if (ler(a) or {}).get("versao") != VERSAO]


def principal(saida):
    """Baixa os preços uma vez e examina quem falta. As duas mesas fazem a prova com os mesmos preços."""
    try:
        casa = saida / "mesa2"; L0 = [json.loads(x) for x in (casa / "noite_diario.jsonl").read_text().splitlines()] if (casa / "noite_diario.jsonl").exists() else []
        H = baixar(casa, tuple(dict.fromkeys(k for r in L0 for k in r["precos"])))
        for nome, classe, arq in faltam(saida):
            L = laudo(H, classe=classe); gravar(arq, L)
            print(f"{nome}, exame do passado: {L['moedas']} moedas, {L['apostas']} apostas, {L['ganhas']} ganhas, US$ {L['final']}, {'aprovada' if L['aprovado'] else 'reprovada'}; {json.dumps(L, ensure_ascii=False)}", flush=True)
    except Exception as ex:
        print(f"exame do passado das mesas 1 e 2 não terminou: {type(ex).__name__}: {ex}", flush=True)

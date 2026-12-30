"""Mesa 3, a dos picos: compra XRP em quedas curtas e vende na volta. Papel e testnet, nunca mainnet. Processo próprio.

Regras escritas em 29/12/2026, antes da primeira ordem. A frequência foi escolhida num passeio aleatório, sem olhar lucro.
- Só XRP contra RLUSD. Olha velas fechadas de 15 minutos.
- Compra: ordem parada no livro da DEX, abaixo da média de 4 horas: 0,7% ou uma oscilação típica de 4 horas, o que for maior.
- Venda: ordem parada 1% acima da compra. Corte de perda em 1,5% e prazo de 12 horas, os dois a mercado, pagando a taxa do pool.
- Fica de fora se o XRP caiu mais de 5% em 24h, se a última hora teve pouco negócio, depois de 4 compras ou de 2 perdas no dia.
- Usa 30% do dinheiro por vez.

Ordem no livro não paga a taxa do pool, só a da rede (0,00001 XRP). Em troca, pode não ser atendida. A simulação é dura de propósito: só conta
como atendida se o preço passar 0,1% além da ordem numa vela com volume de pelo menos 3 vezes a ordem. Se a mesma vela tocar o alvo e o corte,
vale o corte. Uma aposta empata com cerca de 64% de acerto."""
import json
import statistics as st
import time
from dataclasses import dataclass

from . import noite as N
from .noite import XRP
from .noite_dois import gravar, ler
from .placar import linhas, placar

V15 = 900
REDE_XRP = 0.00001


@dataclass(frozen=True)
class RegrasPicos:
    aposta: float = 0.30
    fundo: float = 0.007
    alvo: float = 0.01
    corte: float = 0.015
    prazo: int = 12 * 3600
    tombo: float = 0.05
    volume_hora: float = 3000.0
    compras_dia: int = 4
    perdas_dia: int = 2
    passar: float = 0.001                        # quanto o preço precisa passar da ordem
    vezes_volume: float = 3.0
    liq: float = 3e6


def dol(v, casas=2):
    return f"US$ {v:,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")


pc = lambda v, casas=1: f"{v * 100:.{casas}f}%".replace(".", ",")


class MesaPicos:
    def __init__(self, regras=RegrasPicos(), taxa=0.00315):
        self.regras, self.taxa = regras, taxa; self.caixa = 1000.0; self.pos = {}; self.ordem = None; self.ultima = 0; self.preco = 0.0
        self.feitos, self.fechados = [], []; self.dia = ["", 0, 0]; self.economia = 0.0; self.eventos = []

    CAMPOS = ("caixa", "pos", "ordem", "ultima", "preco", "feitos", "fechados", "dia", "economia")

    def diz(self, a, x, ok=None): self.eventos.append(dict(a=a, t="" if a == "Escriba" else XRP, x=x, ok=ok))

    def patrimonio(self): return self.caixa + sum(p["qtd"] for p in self.pos.values()) * self.preco

    # ---------- ordens ----------
    def comprar(self, t, preco):
        u = self.ordem["usd"]; q = u / preco; self.caixa -= u + REDE_XRP * preco; self.dia[1] += 1; self.economia += u * self.taxa
        self.pos = {XRP: dict(qtd=q, entrada=preco, custo=u, t=t, topo=preco, alvo=preco * (1 + self.regras.alvo), corte=preco * (1 - self.regras.corte), ultimo=preco)}
        self.ordem = None; self.feitos.append(dict(t=t, lado="compra", token=XRP, preco=preco, qtd=q, usd=u, ganho=None, motivo="pico de baixa"))
        self.diz("Gatilho", f"Comprei {dol(u)} de XRP a {dol(preco, 4)}. O preço caiu até a nossa ordem.", True)

    def vender(self, t, preco, motivo):
        p = self.pos.pop(XRP); q, livro = p["qtd"], motivo == "alvo"; bruto = q * preco
        rec = (bruto if livro else N.troca(bruto, self.regras.liq, self.taxa)) - REDE_XRP * preco; ganho = rec - p["custo"]; self.caixa += rec
        if livro: self.economia += bruto * self.taxa
        elif ganho < 0: self.dia[2] += 1
        self.feitos.append(dict(t=t, lado="venda", token=XRP, preco=preco, qtd=q, usd=rec, ganho=ganho, motivo=motivo)); self.fechados.append(dict(t=t, token=XRP, ganho=ganho, motivo=motivo))
        fim = f"{'Lucro' if ganho >= 0 else 'Prejuízo'} de {dol(abs(ganho))}."
        if livro: self.diz("Colheita", f"Subiu até o nosso alvo! {fim}", True)
        elif motivo == "corte": self.diz("Freio", f"Caiu 1,5% desde a compra. Cortei antes de piorar. {fim}", False)
        else: self.diz("Freio", f"Passaram 12 horas e o pico não veio. Mandei sair. {fim}", ganho >= 0)
        self.diz("Gatilho", f"Vendi XRP por {dol(rec)}.", ganho >= 0)

    # ---------- uma vela de 15 minutos ----------
    def vela(self, v):
        ts, ab, al, ba, fe, vol = v; c, t = self.regras, ts + V15; d = time.strftime("%Y-%m-%d", time.gmtime(ts - 3 * 3600))
        if d != self.dia[0]: self.dia = [d, 0, 0]
        if XRP not in self.pos and self.ordem and ba <= self.ordem["preco"] * (1 - c.passar) and vol >= c.vezes_volume * self.ordem["usd"]:
            self.comprar(t, self.ordem["preco"]); novo = True
        else: novo = False
        p = self.pos.get(XRP)
        if p:
            if ba <= p["corte"]: self.vender(t, min(p["corte"], ab) if not novo else p["corte"], "corte")
            elif not novo and al >= p["alvo"] * (1 + c.passar) and vol >= c.vezes_volume * p["custo"]: self.vender(t, p["alvo"], "alvo")
            elif t - p["t"] >= c.prazo: self.vender(t, fe, "prazo")
            else: p["topo"] = max(p["topo"], al); p["ultimo"] = fe
        self.preco = fe; self.ultima = ts

    def armar(self, V):
        """Com a vela fechada, decide onde deixar a ordem de compra. A equipe conta o porquê."""
        c = self.regras; F = [x[4] for x in V[-97:]]; media = st.fmean(F[-16:]); p = self.pos.get(XRP)
        if p:
            self.ordem = None
            self.diz("Freio", f"Vendo se cair até {dol(p['corte'], 4)}. Faltam {pc(max(0, 1 - p['corte'] / self.preco))}.")
            self.diz("Colheita", f"Nossa ordem de venda está no livro a {dol(p['alvo'], 4)}. Falta subir {pc(max(0, p['alvo'] / self.preco - 1))}."); return
        dist = self.preco / media - 1; oscila = st.pstdev([b / a - 1 for a, b in zip(F, F[1:])]) * 4; fundo = max(c.fundo, oscila)
        d24 = F[-1] / F[0] - 1; hora = sum(x[5] for x in V[-4:]); self.ordem = None
        self.diz("Faro", f"O XRP está a {dol(self.preco, 4)}, {pc(abs(dist))} {'abaixo' if dist < 0 else 'acima'} da média de 4 horas. Procuro uma queda de {pc(fundo)}.")
        if d24 < -c.tombo: return self.diz("Perito", f"O XRP caiu {pc(-d24)} em 24 horas. Isso não é pico, é tombo. Hoje não entro.", False)
        self.diz("Perito", f"Em 24 horas o XRP {'subiu' if d24 >= 0 else 'caiu'} {pc(abs(d24))}. Não é tombo, dá para esperar um pico.", True)
        if hora < c.volume_hora: return self.diz("Fluxo", f"Só {dol(hora, 0)} negociados na última hora. É pouco, melhor esperar.", False)
        self.diz("Fluxo", f"{dol(hora, 0)} negociados na última hora. Tem com quem negociar.", True)
        if self.dia[2] >= c.perdas_dia: return self.diz("Balança", "Já perdemos duas vezes hoje. Chega por hoje, voltamos amanhã.", False)
        if self.dia[1] >= c.compras_dia: return self.diz("Balança", "Já fizemos 4 compras hoje, que é o nosso limite.", False)
        usd = round(self.patrimonio() * c.aposta, 2); preco = media * (1 - fundo)
        self.ordem = dict(preco=min(preco, self.preco), usd=usd)
        self.diz("Balança", f"Separei {dol(usd)}, 30% do nosso dinheiro.", True)
        self.diz("Gatilho", f"Deixei a ordem de compra no livro a {dol(self.ordem['preco'], 4)}. Se o preço não cair até lá, não compro.")

    def passo(self, V):
        """Recebe as velas fechadas e atende cada uma ainda não vista. Diz se algo foi negociado."""
        self.eventos = []; n = len(self.feitos); novas = [v for v in V if v[0] > self.ultima]
        if not self.ultima: self.ultima, self.preco = V[-1][0], V[-1][4]
        elif novas:
            if len(novas) > 4: self.ordem = None       # ficou fora do ar: a ordem de compra velha não vale mais
            for v in novas: self.vela(v)
        self.armar(V); return self.feitos[n:]

    def registro(self, t, ordens, V):
        self.diz("Escriba", f"ordens no diário: {len(self.feitos)}")
        return dict(t=t, patrimonio=self.patrimonio(), caixa=self.caixa, eventos=self.eventos, ordens=ordens, nomes={XRP: XRP}, precos={XRP: self.preco}, volumes={XRP: sum(x[5] for x in V[-4:])},
                    pos={k: dict(posto=p["custo"], vale=p["qtd"] * self.preco, entrada=p["entrada"], topo=p["topo"], t=p["t"]) for k, p in self.pos.items()})


def velas(agora):
    """Últimas 45 horas em velas de 15 minutos já fechadas; hora sem negócio repete o preço."""
    L = N.baixar(f"{N.GT}/pools/{N.POOL_XRP}/ohlcv/minute?aggregate=15&limit=180&token=quote")["data"]["attributes"]["ohlcv_list"]
    D = {x[0]: x for x in L if x[0] + V15 <= agora - 30}; S = []
    fim = max(D); atual = int((agora - 30) // V15) * V15 - V15       # última que já devia ter fechado
    if atual > fim and agora - (atual + V15) > 600: fim = atual      # dez minutos depois, é falta de negócio mesmo, não atraso
    for t in range(min(D), fim + 1, V15):
        S.append([t, *map(float, D[t][1:])] if t in D else [t, *[S[-1][4]] * 4, 0.0])
    if len(S) < 97: raise RuntimeError(f"só {len(S)} velas de 15 minutos")
    return S


class Picos:
    def __init__(self, saida, rede=None):
        self.saida, self.eu, self.pub, self.rede = saida, saida / "mesa3", saida / "noite", rede
        self.eu.mkdir(parents=True, exist_ok=True); self.pub.mkdir(parents=True, exist_ok=True)
        self.diario, self.estado = self.eu / "noite_diario.jsonl", self.eu / "noite_estado.json"; self.carregar(); self.em_dia = rede is None; self.tentar = self.proxima = 0.0

    def carregar(self):
        self.m = MesaPicos()
        for k, v in (ler(self.estado) or {}).items(): setattr(self.m, k, v)
        L = linhas(self.diario); self.anotado = L[-1]["t"] if L else 0

    def painel(self):
        casa = self.pub / "mesa3.html"
        if not self.diario.exists(): casa.write_text((N.RAIZ / "mesa2_espera.html").read_text().replace("Mesa 2", "Mesa 3").replace("na próxima reunião, no mesmo horário da Mesa 1: por volta de 1h05, 5h05, 9h05, 13h05, 17h05 ou 21h05", "em até 15 minutos, assim que ler o preço do XRP")); return
        X = N.dados_vivo(self.eu, self.rede); m = self.m; P = X["passos"][-150:]; k = min(len(X["ts"]), len(P) + 42)
        for p, r in zip(P, linhas(self.diario)[-150:]):
            for q, o in zip(p["pos"].values(), r["pos"].values()): q.append(o["topo"])
        X.update(mesa=3, passos=P, ini=k - len(P), ts=X["ts"][-k:], tokens={a: {b: c[-k:] for b, c in T.items()} for a, T in X["tokens"].items()}, fim=[[f["t"], round(f["ganho"], 2)] for f in m.fechados])
        C = [f for f in m.feitos if f["lado"] == "compra"]; g = lambda x: [f["ganho"] for f in m.fechados if f["motivo"] == x]; soma = lambda L: f"{'+' if sum(L) >= 0 else '-'}{dol(abs(sum(L)))}"
        X["contas"] = {"Faro": "Refaço a conta a cada 15 minutos.", "Fluxo": "Exijo US$ 3.000 negociados na última hora.", "Perito": "Fico de fora quando o XRP cai mais de 5% em um dia.",
                       "Balança": f"Compras até agora: {len(C)}. No máximo 4 por dia.", "Gatilho": f"Ordens executadas: {len(m.feitos)}. Taxa de pool que deixamos de pagar com ordens no livro: {dol(m.economia)}.",
                       "Freio": f"Cortes: {len(g('corte'))} ({soma(g('corte'))}). Saídas por prazo: {len(g('prazo'))} ({soma(g('prazo'))}).", "Colheita": f"Alvos atingidos: {len(g('alvo'))} ({soma(g('alvo'))}).",
                       "Escriba": f"Apostas encerradas: {len(m.fechados)}, {sum(f['ganho'] > 0 for f in m.fechados)} com lucro."}
        N.pagina(casa, X, "painel_mesa2_modelo.html"); placar(self.saida)

    def passo(self):
        agora = time.time(); fez = False
        if agora - self.m.ultima >= 2 * V15 + 60 and agora >= self.proxima:      # já fechou vela nova, com um minuto de folga
            self.proxima = agora + 150; V = velas(agora)
            if V[-1][0] > self.m.ultima:
                O = self.m.passo(V); t = V[-1][0] + V15
                if O or t - self.anotado >= 3600:            # anota quando negocia, ou uma vez por hora
                    if not (self.eu / "noite_antes.json").exists():
                        H = [x for x in V if (x[0] + V15) % 3600 == 0 and x[0] + V15 < t]
                        gravar(self.eu / "noite_antes.json", dict(ts=[x[0] + V15 for x in H], c={XRP: [x[4] for x in H]}, v={XRP: [0.0] * len(H)}))
                    r = self.m.registro(t, O, V)
                    with self.diario.open("a") as f: f.write(json.dumps(r, ensure_ascii=False) + "\n")
                    self.anotado = t; fez = True; self.em_dia = self.rede is None; self.tentar = 0
                    print(time.strftime("%d/%m %H:%M"), "mesa 3", dol(r["patrimonio"]), "|", "; ".join(f"{e['a']}: {e['x']}" for e in r["eventos"]), flush=True)
                gravar(self.estado, {k: getattr(self.m, k) for k in MesaPicos.CAMPOS})
                if fez: self.painel()
        if not self.em_dia and agora >= self.tentar and self.diario.exists():
            self.em_dia = self.rede.sincronizar(self.m, self.diario.read_text().splitlines()); self.tentar = time.time() + 600; self.painel()
        return fez


def ao_vivo(saida, rede=None):
    d = Picos(saida, rede); d.painel()
    try: d.m.taxa = N.taxa_amm(*N.POOL_XRP[:-4].split(".")) or d.m.taxa
    except Exception as ex: print(f"mesa 3: taxa do pool não consultada, uso {pc(d.m.taxa, 3)} ({type(ex).__name__})", flush=True)
    print(f"Mesa 3 pronta. Taxa do pool XRP/RLUSD: {pc(d.m.taxa, 3)}", flush=True)
    while True:
        try: d.passo(); time.sleep(20)
        except Exception as ex:
            print(time.strftime("%d/%m %H:%M"), f"mesa 3: {type(ex).__name__}: {ex}", flush=True); x = d.m.taxa; d.carregar(); d.m.taxa = x; time.sleep(120)

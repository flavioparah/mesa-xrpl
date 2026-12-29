"""Mesa da Noite: oito agentes caçam tokens do XRP Ledger com dinheiro de MENTIRA e preço real.

    Faro -> Fluxo -> Perito -> Balança -> Gatilho        entram
    Freio, Colheita                                      saem
    Escriba                                              anota tudo

Este módulo não conhece carteira, não assina e não envia ordem. Quem repete as ordens na testnet é noite_rede.py. Nada aqui abre a mainnet.
As regras e os critérios foram escritos antes da primeira rodada."""
import csv
import json
import math
import random
import statistics as st
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

from .validacao import RAIZ, metricas

VELA = 4 * 3600
ANO = 365 * 6                                    # velas de 4h por ano
HIST = 42                                        # uma semana de velas antes de opinar


@dataclass(frozen=True)
class Regras:
    alta_de: int = 12                            # Faro: fecha acima de tudo dos últimos 2 dias
    ema: tuple = (8, 36)                         # e com a média curta acima da longa
    volume_x: float = 2.0                        # Fluxo: o dobro do volume típico da semana
    volume_min: float = 500.0
    liq_min: float = 25_000.0                    # Perito
    idade_min: float = 30.0                      # dias
    fatia: float = 0.10                          # Balança: 10% do patrimônio por aposta
    impacto_max: float = 0.015                   # nunca mover o preço mais que 1,5%
    posicoes: int = 3
    ordem_min: float = 5.0
    perda: float = 0.15                          # Freio: 15% abaixo da entrada
    recuo: float = 0.20                          # ou 20% abaixo do topo
    alvo: float = 0.50                           # Colheita: vende metade com 50% de lucro
    taxa: float = 0.01                           # teto de taxa de um AMM do XRPL, quando não se sabe a real


def ema(x, n):
    k, e = 2 / (n + 1), x[0]
    for v in x[1:]:
        e += k * (v - e)
    return e


def troca(usd, liq, taxa):
    """Quanto sobra de uma ordem num pool de produto constante com liq/2 de cada lado."""
    e, lado = usd * (1 - taxa), liq / 2
    return e * lado / (lado + e)


def nome_usd(v):
    return f"US$ {v:,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


@dataclass
class Noite:
    regras: Regras = field(default_factory=Regras)
    caixa: float = 1000.0
    pos: dict = field(default_factory=dict)      # token -> qtd, custo, entrada, topo, colhido, t
    feitos: list = field(default_factory=list)   # ordens executadas
    fechados: list = field(default_factory=list) # resultado de cada posição encerrada
    eventos: list = field(default_factory=list)  # da volta atual

    def diz(self, agente, texto, token="", ok=None):
        self.eventos.append(dict(a=agente, t=token, x=texto, ok=ok))

    def patrimonio(self, M):
        return self.caixa + sum(p["qtd"] * (M[k]["c"][-1] if k in M else p["ultimo"]) for k, p in self.pos.items())

    # ---------- quem sai ----------
    def vender(self, t, k, m, parte, motivo):
        p = self.pos[k]; preco = m["c"][-1]; q = p["qtd"] * parte
        rec = troca(q * preco, m["liq"], m.get("taxa") or self.regras.taxa)
        custo = p["custo"] * parte; self.caixa += rec
        p["qtd"] -= q; p["custo"] -= custo; p["ganho"] += rec - custo
        self.feitos.append(dict(t=t, lado="venda", token=k, preco=preco, qtd=q, usd=rec, ganho=rec - custo, motivo=motivo))
        self.diz("Gatilho", f"vendeu {nome_usd(rec)}", k, rec >= custo)
        if parte == 1:
            self.fechados.append(dict(token=k, inicio=p["t"], fim=t, posto=p["posto"], ganho=p["ganho"])); del self.pos[k]

    def saidas(self, t, M):
        c = self.regras
        for k in list(self.pos):
            if k not in M: continue
            p, preco = self.pos[k], M[k]["c"][-1]
            p["topo"] = max(p["topo"], preco); p["ultimo"] = preco
            r, d = preco / p["entrada"] - 1, 1 - preco / p["topo"]
            if r <= -c.perda or d >= c.recuo:
                self.diz("Freio", f"{d:.0%} abaixo do topo" if r > -c.perda else f"{-r:.0%} abaixo da entrada", k, False)
                self.vender(t, k, M[k], 1, "freio")
            elif r >= c.alvo and not p["colhido"]:
                self.diz("Colheita", f"subiu {r:.0%}, realiza metade", k, True); p["colhido"] = True
                self.vender(t, k, M[k], .5, "colheita")

    # ---------- quem entra ----------
    def faro(self, m):
        c, r = m["c"], self.regras
        return len(c) > HIST and c[-1] > max(c[-1 - r.alta_de:-1]) and ema(c[-HIST:], r.ema[0]) > ema(c[-HIST:], r.ema[1])

    def fluxo(self, m):
        v = m["v"]; tipico = st.median(v[-1 - HIST:-1])
        return v[-1] >= max(self.regras.volume_min, self.regras.volume_x * tipico), v[-1] / max(tipico, 1)

    def perito(self, m):
        c = self.regras
        if m["liq"] < c.liq_min: return f"pool raso, {nome_usd(m['liq'])}"
        if m["idade"] < c.idade_min: return f"só {m['idade']:.0f} dias de vida"
        return m["risco"]() if callable(m.get("risco")) else m.get("risco") or ""

    def balanca(self, M, m):
        c = self.regras; lado = m["liq"] / 2
        return min(c.fatia * self.patrimonio(M), self.caixa, lado * c.impacto_max / (1 - c.impacto_max))

    def comprar(self, t, k, m, usd):
        preco = m["c"][-1]; q = troca(usd, m["liq"], m.get("taxa") or self.regras.taxa) / preco
        self.caixa -= usd
        self.pos[k] = dict(qtd=q, custo=usd, posto=usd, entrada=preco, topo=preco, ultimo=preco, colhido=False, ganho=0.0, t=t)
        self.feitos.append(dict(t=t, lado="compra", token=k, preco=preco, qtd=q, usd=usd, ganho=None, motivo="sinal"))
        self.diz("Gatilho", f"comprou {nome_usd(usd)}", k, True)

    def volta(self, t, M):
        """M: token -> c (fechamentos até agora), v (volumes), liq, idade em dias, taxa, risco. Só passado, nunca futuro."""
        self.eventos = []; n = len(self.feitos)
        self.saidas(t, M)
        vendidos = {f["token"] for f in self.feitos[n:]}
        sinais = [k for k in M if k not in self.pos and k not in vendidos and self.faro(M[k])]
        if not sinais and M:
            k = max(M, key=lambda k: M[k]["c"][-1] / M[k]["c"][-min(7, len(M[k]["c"]))])
            self.diz("Faro", "maior alta em 24h, sem rompimento", k)
        for k in sorted(sinais, key=lambda k: -self.fluxo(M[k])[1]):
            m = M[k]; self.diz("Faro", "rompeu a máxima de 2 dias", k, True)
            passa, x = self.fluxo(m); pouco = m["v"][-1] < self.regras.volume_min
            self.diz("Fluxo", f"só {nome_usd(m['v'][-1])} em 4h" if pouco and not passa else f"volume {x:.1f}x o normal".replace(".", ","), k, passa)
            if not passa: continue
            veto = self.perito(m); self.diz("Perito", veto or "liquidez e idade ok", k, not veto)
            if veto: continue
            if len(self.pos) >= self.regras.posicoes:
                self.diz("Balança", f"já tem {self.regras.posicoes} posições", k, False); continue
            usd = self.balanca(M, m)
            if usd < self.regras.ordem_min:
                self.diz("Balança", "sem caixa para a ordem mínima", k, False); continue
            self.diz("Balança", f"{nome_usd(usd)}, {usd / self.patrimonio(M):.0%} do patrimônio", k, True)
            self.comprar(t, k, m, usd)
        if len(self.feitos) > n: self.diz("Escriba", f"ordens no diário: {len(self.feitos)}")
        return dict(t=t, patrimonio=self.patrimonio(M), caixa=self.caixa, eventos=self.eventos, ordens=self.feitos[n:],
                    pos={k: dict(posto=p["custo"], vale=p["qtd"] * p["ultimo"], entrada=p["entrada"], topo=p["topo"], t=p["t"]) for k, p in self.pos.items()})


# ---------- replay com velas reais ----------
# GeckoTerminal, 23/12/2026: dólares no pool (os dois lados) e criação do pool
POOLS = {"XAH": (156570, "2024-02-24"), "EVR": (156187, "2024-06-18"), "SEAL": (73725, "2025-04-13"),
         "SHX": (124704, "2025-04-26"), "NORTH": (32470, "2025-10-25")}
CRITERIOS = {
    "amostra": "Pelo menos 30 posições encerradas",
    "lucro": "Termina no lucro depois de taxa e impacto",
    "queda": "Queda máxima de até 30%",
    "segurar": "Rende mais que comprar os 5 tokens e segurar",
    "sorte": "Melhor que 95% das entradas em horários sorteados",
    "custos": "Continua no lucro com o dobro da taxa",
}


def velas():
    V = {}
    with open(RAIZ / "dados/tokens_4h.csv") as f:
        for r in csv.DictReader(f):
            V.setdefault(r["token"], []).append((int(r["inicio"]) + VELA, float(r["fecha"]), float(r["volume_usd"])))
    return V


def mercado(V, i, taxa):
    M = {}
    for k, L in V.items():
        nasceu = time.mktime(time.strptime(POOLS[k][1], "%Y-%m-%d"))
        M[k] = dict(c=[x[1] for x in L[:i + 1]], v=[x[2] for x in L[:i + 1]], liq=POOLS[k][0], idade=(L[i][0] - nasceu) / 86400, taxa=taxa)
    return M


def rodar(V, regras=Regras(), taxa=None, entradas=None):
    """entradas: {vela: [tokens]} troca o sinal por entradas dadas (sorteio); saídas e tamanho continuam iguais."""
    m = Noite(regras); n = len(next(iter(V.values()))); D = []
    if entradas is not None:
        m.faro = lambda x: x["quer"]; m.fluxo = lambda x: (True, 1.0)
    for i in range(HIST, n):
        M = mercado(V, i, taxa or regras.taxa)
        if entradas is not None:
            for k in M: M[k]["quer"] = k in entradas.get(i, ())
        D.append(m.volta(next(iter(V.values()))[i][0], M))
    return m, D


def numeros(m, D):
    c = [1000.0] + [x["patrimonio"] for x in D]; r = metricas(c)
    g = [x["ganho"] for x in m.fechados]
    return dict(final=c[-1], retorno=r["retorno"], queda=r["queda"], fechadas=len(g), ganhas=sum(x > 0 for x in g), ordens=len(m.feitos),
                abertas=len(m.pos), melhor=max(g, default=0), pior=min(g, default=0))


def segurar(V, taxa):
    n = len(next(iter(V.values()))); q = {k: troca(200, POOLS[k][0], taxa) / L[HIST][1] for k, L in V.items()}
    return [1000.0] + [sum(q[k] * V[k][i][1] for k in V) for i in range(HIST, n)]


OUSADA = Regras(fatia=0.85, impacto_max=0.5)     # mesmas regras com a aposta do vídeo: 85% do patrimônio de uma vez


def laudo(sorteios=1000, semente=11):
    V = velas(); m, D = rodar(V); a = numeros(m, D); n = len(next(iter(V.values())))
    mo, Do = rodar(V, OUSADA); dobro = numeros(*rodar(V, taxa=2 * Regras().taxa)); h = segurar(V, Regras().taxa)
    rnd = random.Random(semente); S = []; compras = sum(f["lado"] == "compra" for f in m.feitos)
    for _ in range(sorteios):
        E = {}
        for _ in range(compras): E.setdefault(rnd.randrange(HIST, n), []).append(rnd.choice(list(V)))
        S.append(numeros(*rodar(V, entradas=E))["final"])
    pct = sum(s < a["final"] for s in S) / sorteios
    passou = dict(amostra=a["fechadas"] >= 30, lucro=a["retorno"] > 0, queda=a["queda"] <= .3, segurar=a["final"] > h[-1],
                  sorte=pct >= .95, custos=dobro["retorno"] > 0)
    R = dict(mesa=a, ousada=numeros(mo, Do), dobro=dobro, segurar=metricas(h), sorte=dict(percentil=pct, mediana=st.median(S), sorteios=sorteios),
             criterios={k: dict(texto=CRITERIOS[k], passou=bool(x)) for k, x in passou.items()}, aprovado=all(passou.values()))
    return R, D, Do, h


# ---------- ao vivo, em papel ----------
GT = "https://api.geckoterminal.com/api/v2/networks/xrpl"
ESTAVEIS = {"RLUSD", "USDC", "USDT", "USDV", "USD", "CNY", "EUR", "EURCV", "USDB", "XSGD"}


def baixar(url, esperas=(20, 60, 120)):
    for e in (*esperas, None):
        try:
            return json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "mesa-xrpl", "Accept": "application/json"}), timeout=30))
        except (OSError, ValueError) as ex:      # inclui o 429 do limite de pedidos
            if e is None: raise RuntimeError(f"GeckoTerminal não respondeu: {ex}")
            time.sleep(e)


def moeda(cod):
    if len(cod) != 40: return cod
    return bytes.fromhex(cod).rstrip(b"\0").decode("ascii", "replace")


def risco_emissor(conta):
    """O 'rug check' do XRPL: quem emitiu ainda pode imprimir mais, congelar ou tomar de volta?"""
    from .lp import perguntar
    try:
        r = perguntar("account_info", account=conta, ledger_index="validated")
    except RuntimeError:
        return "não deu para conferir o emissor"         # na dúvida, não entra
    if "account_data" not in r: return "emissor não encontrado"
    a, f = r["account_data"], r["account_data"].get("Flags", 0)
    if f & 0x80000000: return "emissor pode tomar o token de volta"
    if f & 0x00400000: return "token congelado pelo emissor"
    if a.get("TransferRate", 0) > 1_000_000_000: return f"cobra {a['TransferRate'] / 1e7 - 100:.1f}% por transferência"
    if not f & 0x00100000 or a.get("RegularKey") not in (None, "rrrrrrrrrrrrrrrrrrrrBZbvji", "rrrrrrrrrrrrrrrrrrrrrhoLvTp"):
        return "emissor ainda pode criar mais tokens"
    return ""


def taxa_amm(cod, emissor):
    from .lp import perguntar
    try:
        r = perguntar("amm_info", asset=dict(currency="XRP"), asset2=dict(currency=cod, issuer=emissor))
    except RuntimeError:
        return None                                      # sem resposta, vale o teto de 1%
    return r["amm"]["trading_fee"] / 1e5 if "amm" in r else None


XRP = "XRP"                                     # a moeda da própria rede: comprada com RLUSD, no maior pool do ledger
POOL_XRP = "524C555344000000000000000000000000000000.rMxCKbEDwqr76QuheSUMdEGf4B9xJ8m5De_XRP"


def olhar(agora, guardados=(), limite=12, pausa=2.5):
    """Uma leitura do mercado. Usa só velas já fechadas; o preço da ordem é o atual."""
    P = {p["attributes"]["address"]: p["attributes"] for p in baixar(f"{GT}/pools?page=1&sort=h24_volume_usd_desc")["data"]}
    falta = [a for a in dict.fromkeys([POOL_XRP, *guardados]) if a != XRP and a not in P]
    if falta:
        P.update({p["attributes"]["address"]: p["attributes"] for p in baixar(f"{GT}/pools/multi/{','.join(falta)}")["data"]})
    bons = [a for a in P if a.endswith("_XRP") and moeda(a.split(".")[0]) not in ESTAVEIS]
    M = {}
    if POOL_XRP in P: P[XRP] = P[POOL_XRP]
    for a in dict.fromkeys([XRP, *guardados, *bons[:limite]]):        # o XRP entra sempre, sem tirar a vaga de ninguém
        if a not in P: continue
        eh_xrp = a == XRP; pool = POOL_XRP if eh_xrp else a; lado = "&token=quote" if eh_xrp else ""
        time.sleep(pausa)                        # o plano grátis aceita poucos pedidos por minuto
        L = baixar(f"{GT}/pools/{urllib.parse.quote(pool, safe='._')}/ohlcv/hour?aggregate=4&limit={HIST + 10}{lado}")["data"]["attributes"]["ohlcv_list"]
        L = sorted(x for x in L if x[0] + VELA <= agora)
        if len(L) < 2: continue
        V = {x[0]: x for x in L}; c, v, ult = [], [], L[0][4]
        for t in range(L[0][0], int(agora // VELA) * VELA, VELA):       # vela sem negócio: preço anterior, volume zero
            ult = V[t][4] if t in V else ult; c.append(ult); v.append(V[t][5] if t in V else 0.0)
        cod, resto = pool.split(".", 1); emissor = resto[:-4]; p = P[a]
        c[-1] = float(p["quote_token_price_usd" if eh_xrp else "base_token_price_usd"])
        nasceu = time.mktime(time.strptime(p["pool_created_at"], "%Y-%m-%dT%H:%M:%SZ"))
        M[a] = dict(c=c, v=v, liq=float(p["reserve_in_usd"] or 0), idade=(agora - nasceu) / 86400, taxa=taxa_amm(cod, emissor),
                    risco="" if eh_xrp else lambda e=emissor: risco_emissor(e), nome=XRP if eh_xrp else moeda(cod))   # XRP não tem emissor
    return M


# ---------- painel ----------
def passo(r, n=lambda k: k):
    return dict(t=r["t"], p=round(r["patrimonio"], 2), cx=round(r["caixa"], 2), ev=[[e["a"], n(e["t"]), e["x"], e["ok"]] for e in r["eventos"]],
                pos={n(k): [round(p["posto"], 2), round(p["vale"], 2), p["entrada"], p["t"]] for k, p in r["pos"].items()},
                od=[[o["lado"], n(o["token"]), round(o["usd"], 2), None if o["ganho"] is None else round(o["ganho"], 2)] for o in r["ordens"]])


def pagina(destino, X, modelo="painel_noite_modelo.html"):
    d = json.dumps(X, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text((RAIZ / modelo).read_text().replace("/*DADOS*/null", d))


def painel_replay(destino, R, D, Do, h):
    V = velas()
    pagina(destino, dict(modo="replay", ini=HIST, tokens={k: dict(c=[x[1] for x in L], v=[x[2] for x in L]) for k, L in V.items()},
                         ts=[x[0] for x in next(iter(V.values()))], passos=[passo(r) for r in D], ousada=[round(r["patrimonio"], 2) for r in Do],
                         segurar=[round(x, 2) for x in h[1:]], laudo=R))


def painel_vivo(saida, rede=None):
    pagina(saida / "noite/index.html", dados_vivo(saida, rede))


def dados_vivo(saida, rede=None):
    L = [json.loads(x) for x in (saida / "noite_diario.jsonl").read_text().splitlines()][-1080:]     # 180 dias
    N = {}
    for r in L: N.update(r["nomes"])
    vistos = list(N.values()); nome = lambda k: k and (N.get(k, k) if vistos.count(N.get(k)) < 2 else f"{N[k]} {k.split('.')[1][:5]}")
    # velas de antes da primeira volta, para o gráfico não nascer vazio
    A = json.loads((saida / "noite_antes.json").read_text()) if (saida / "noite_antes.json").exists() else dict(ts=[], c={}, v={})
    vazio = [None] * len(A["ts"])
    def serie(k, tipo, chave):                    # moeda que entrou depois: completa as reuniões antigas com as velas dela
        velhas = A.get("depois", {}).get(k, {}).get(tipo, {})
        return A[tipo].get(k, vazio) + [r.get(chave, {}).get(k, velhas.get(str(int(r["t"] // VELA * VELA)))) for r in L]
    T = {nome(k): dict(c=serie(k, "c", "precos"), v=serie(k, "v", "volumes"))
         for k in L[-1]["precos"]}
    return dict(modo="papel", ini=len(A["ts"]), tokens=T, ts=A["ts"] + [r["t"] for r in L], passos=com_rede([passo(r, nome) for r in L], rede), rede=publico(rede))


def deixar_leitura(saida, M, t):
    """A Mesa 2 decide com esta mesma leitura. Se algo falhar aqui, a Mesa 1 nem percebe."""
    try:
        d = dict(t=t, M={k: {x: y for x, y in m.items() if x != "risco"} for k, m in M.items()})
        tmp = saida / "noite_leitura.tmp"; tmp.write_text(json.dumps(d)); tmp.replace(saida / "noite_leitura.json")
    except Exception as ex:
        print(f"leitura para a mesa 2 não gravada: {type(ex).__name__}: {ex}", flush=True)


def publico(rede):
    return {k: v for k, v in rede.painel().items() if k != "reg"} if rede else None


def com_rede(passos, rede):
    """Põe em cada reunião e em cada ordem o código da transação na testnet."""
    reg = rede.painel()["reg"] if rede else {}
    for p in passos:
        g = reg.get(str(p["t"]))
        if g:
            p["tx"] = g.get("ata", "")
            for o, h in zip(p["od"], g["od"]): o.append(h)
    return passos


def guardar_antes(saida, M, agora):
    n = HIST; completa = lambda x: ([None] * n + x[:-1])[-n:]
    (saida / "noite_antes.json").write_text(json.dumps(dict(ts=[int(agora // VELA - n + i) * VELA for i in range(n)],
                                                            c={k: completa(m["c"]) for k, m in M.items()}, v={k: completa(m["v"]) for k, m in M.items()})))


def completar_antes(saida, M, agora):
    """Uma moeda nova na lista ganha o passado que as outras já têm no gráfico."""
    arq = saida / "noite_antes.json"; A = json.loads(arq.read_text()); novas = [k for k in M if k not in A["c"]]
    for k in novas:
        m = M[k]; n = len(m["c"]); fecho = int(agora // VELA) * VELA      # a última vela já traz o preço de agora: fica fora
        S = {t: {str(fecho - (n - 1 - i) * VELA): m[t][i] for i in range(n - 1)} for t in "cv"}
        for t in "cv": A[t][k] = [S[t].get(str(x)) for x in A["ts"]]
        A.setdefault("depois", {})[k] = S
    if novas: arq.write_text(json.dumps(A))


ESPERA = """<!DOCTYPE html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><meta http-equiv="refresh" content="20">
<title>Mesa da Noite</title><body style="background:#1a1022;color:#f7efe0;font:18px/1.5 system-ui;padding:32px"><h1>Mesa da Noite</h1>
<p>As corujas estão lendo o mercado pela primeira vez. Isso leva alguns minutos, e a página abre sozinha.</p>"""


def ao_vivo(saida, voltas=None, rede=None):
    """Uma volta por vela de 4h. Estado e diário ficam em disco, então reiniciar não apaga a carteira de papel."""
    guarda, diario = saida / "noite_estado.json", saida / "noite_diario.jsonl"; m = Noite()
    if guarda.exists():
        for k, v in json.loads(guarda.read_text()).items(): setattr(m, k, v)
    def dormir(ate):                              # enquanto espera, põe a testnet em dia; se ela falhar, tenta a cada 10 minutos
        em_dia = False
        while rede and not em_dia:
            em_dia = rede.sincronizar(m, diario.read_text().splitlines() if diario.exists() else []); painel_vivo(saida, rede)
            if not em_dia:
                if ate - time.time() <= 600: break
                time.sleep(600)
        if ate > time.time(): time.sleep(ate - time.time())
    casa = saida / "noite/index.html"; casa.parent.mkdir(parents=True, exist_ok=True)
    if not casa.exists(): casa.write_text(ESPERA)
    if diario.exists() and diario.stat().st_size:                    # reinício ou novo deploy
        painel_vivo(saida, rede); ultima = json.loads(diario.read_text().splitlines()[-1])["t"]
        if ultima // VELA == time.time() // VELA:                    # já decidiu nesta vela: espera a próxima
            print("Retomando. Próxima decisão na virada da vela de 4 horas.", flush=True)
            if voltas is not None: return
            dormir(time.time() // VELA * VELA + VELA + 120)
    n = 0
    while voltas is None or n < voltas:
        try:
            r = m.volta(int(time.time()), M := olhar(time.time(), tuple(m.pos)))
            r["nomes"] = {k: x["nome"] for k, x in M.items()}; r["precos"] = {k: x["c"][-1] for k, x in M.items()}
            r["volumes"] = {k: x["v"][-1] for k, x in M.items()}
            if not (saida / "noite_antes.json").exists(): guardar_antes(saida, M, r["t"])
            completar_antes(saida, M, r["t"])
            with diario.open("a") as f: f.write(json.dumps(r, ensure_ascii=False) + "\n")
            tmp = guarda.with_suffix(".tmp"); tmp.write_text(json.dumps(dict(caixa=m.caixa, pos=m.pos, feitos=m.feitos, fechados=m.fechados))); tmp.replace(guarda)
            deixar_leitura(saida, M, r["t"]); painel_vivo(saida, rede)
            print(time.strftime("%d/%m %H:%M"), nome_usd(r["patrimonio"]), "|", "; ".join(f"{e['a']}: {r['nomes'].get(e['t'], e['t'])} {e['x']}" for e in r["eventos"]), flush=True)
        except Exception as ex:                  # rede fora: anota, mantém a carteira e tenta em 10 minutos
            print(time.strftime("%d/%m %H:%M"), f"sem leitura: {type(ex).__name__}: {ex}", flush=True); time.sleep(600)
            n += 1; continue
        n += 1
        dormir(time.time() // VELA * VELA + VELA + 120 if voltas is None or n < voltas else 0)

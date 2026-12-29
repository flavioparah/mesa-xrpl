"""Mesa 2: roda ao lado da Mesa da Noite, em outro processo, com carteira própria. Aqui também não há carteira real nem mainnet.

Regras escritas em 29/12/2026, antes da primeira reunião. O que muda em relação à Mesa 1:
1. Freio de plantão: entre as reuniões, confere o preço a cada 10 minutos. Só vende se a segunda leitura, um minuto depois, confirmar.
2. Faro não persegue disparada: fica fora a moeda que subiu em 24h mais que o dobro do que costuma variar em 24h.
3. Só olha moeda com negociação: pelo menos US$ 25 mil no pool e negócios em 3 das últimas 6 velas.
Todo o resto (10% por aposta, 3 posições, limites de perda e de lucro) é igual. A Mesa 1 lê o mercado; esta usa a mesma leitura."""
import json
import shutil
import statistics as st
import time
from dataclasses import dataclass

from . import noite as N
from .noite import HIST, VELA, XRP, Noite, Regras
from .validacao import RAIZ

PLANTAO = 600


@dataclass(frozen=True)
class RegrasDois(Regras):
    esticada_x: float = 2.0                      # vezes a variação típica de 24h
    tipico_min: float = 0.02                     # moeda parada: conta como se variasse 2% por dia
    velas_vivas: int = 3                         # das últimas 6


class MesaDois(Noite):
    def __init__(self, regras=RegrasDois()):
        super().__init__(regras)

    def ritmo(self, m):
        """Alta em 24h e a variação típica de 24h na semana anterior a ela."""
        c = m["c"]; n = len(c)
        return c[-1] / c[-7] - 1, max(self.regras.tipico_min, st.median(abs(c[i] / c[i - 6] - 1) for i in range(n - 36, n - 6)))

    def esticada(self, m):
        alta, tipico = self.ritmo(m); return alta > self.regras.esticada_x * tipico

    def viva(self, m):
        return m["liq"] >= self.regras.liq_min and sum(v > 0 for v in m["v"][-6:]) >= self.regras.velas_vivas

    def faro(self, m):
        return super().faro(m) and not self.esticada(m)

    def volta(self, t, M):
        self.vistas = {k: m for k, m in M.items() if k == XRP or k in self.pos or self.viva(m)}
        fora = [k for k, m in self.vistas.items() if k not in self.pos and Noite.faro(self, m) and self.esticada(m)]
        r = super().volta(t, self.vistas)
        for k in fora:
            alta, tipico = self.ritmo(M[k]); r["eventos"].insert(0, dict(a="Faro", t=k, x=f"disparou {alta:.0%} em 24h, o normal é {tipico:.0%}", ok=False))
        for k, p in self.pos.items():
            if k in M: p["taxa"] = M[k].get("taxa")
        return r

    def em_perigo(self, precos):
        """Atualiza o topo e diz quem passou do limite. Mesmos limites da Mesa 1."""
        c, S = self.regras, []
        for k, p in self.pos.items():
            if k not in precos: continue
            v = precos[k][0]; p["topo"] = max(p["topo"], v); p["ultimo"] = v
            if v / p["entrada"] - 1 <= -c.perda or 1 - v / p["topo"] >= c.recuo: S.append(k)
        return S

    def plantao(self, t, precos, vender):
        self.eventos = []; n = len(self.feitos); c = self.regras
        for k in vender:
            p, (v, liq) = self.pos[k], precos[k]; r, d = v / p["entrada"] - 1, 1 - v / p["topo"]
            self.diz("Freio", f"{d:.0%} abaixo do topo" if r > -c.perda else f"{-r:.0%} abaixo da entrada", k, False)
            self.vender(t, k, dict(c=[v], liq=liq, taxa=p.get("taxa")), 1, "freio")
        self.diz("Escriba", f"ordens no diário: {len(self.feitos)}")
        return dict(t=t, tipo="plantao", patrimonio=self.patrimonio({}), caixa=self.caixa, eventos=self.eventos, ordens=self.feitos[n:],
                    pos={k: dict(posto=p["custo"], vale=p["qtd"] * p["ultimo"], entrada=p["entrada"], topo=p["topo"], t=p["t"]) for k, p in self.pos.items()})


def ler(arq, padrao=None):
    try: return json.loads(arq.read_text())
    except (OSError, ValueError): return padrao


def gravar(arq, d):
    t = arq.with_suffix(".tmp"); t.write_text(json.dumps(d, ensure_ascii=False)); t.replace(arq)


def linhas(arq):
    return [json.loads(x) for x in arq.read_text().splitlines()] if arq.exists() else []


def precos_agora(tokens):
    """Preço e liquidez de agora: um pedido só, qualquer que seja o número de moedas."""
    pools = [N.POOL_XRP, *(k for k in tokens if k != XRP)]; S = {}
    for p in N.baixar(f"{N.GT}/pools/multi/{','.join(pools)}")["data"]:
        a = p["attributes"]; x = a["address"] == N.POOL_XRP; v, liq = a["quote_token_price_usd" if x else "base_token_price_usd"], float(a["reserve_in_usd"] or 0)
        if v and liq > 0: S[XRP if x else a["address"]] = (float(v), liq)
    return S


class Dupla:
    def __init__(self, saida, rede=None):
        self.saida, self.eu, self.pub, self.rede = saida, saida / "mesa2", saida / "noite", rede
        self.eu.mkdir(parents=True, exist_ok=True); self.pub.mkdir(parents=True, exist_ok=True)
        self.diario, self.estado = self.eu / "noite_diario.jsonl", self.eu / "noite_estado.json"
        shutil.copy(RAIZ / "placar.js", self.pub / "placar.js"); self.carregar()
        self.visto = 0.0; self.em_dia = rede is None; self.tentar = 0.0

    def carregar(self):
        self.m = MesaDois()
        for k, v in (ler(self.estado) or {}).items(): setattr(self.m, k, v)
        L = linhas(self.diario); self.ultima = max((r["t"] for r in L if r.get("tipo") != "plantao"), default=0)

    def anotar(self, r):
        m = self.m
        with self.diario.open("a") as f: f.write(json.dumps(r, ensure_ascii=False) + "\n")
        gravar(self.estado, dict(caixa=m.caixa, pos=m.pos, feitos=m.feitos, fechados=m.fechados)); self.em_dia = self.rede is None; self.tentar = 0
        print(time.strftime("%d/%m %H:%M"), "mesa 2", N.nome_usd(r["patrimonio"]), "|", "; ".join(f"{e['a']}: {r['nomes'].get(e['t'], e['t'])} {e['x']}" for e in r["eventos"]), flush=True)

    def reuniao(self, L):
        m = self.m; M = {}
        for k, x in L["M"].items():
            M[k] = dict(x, risco="" if k == XRP else lambda e=k.split(".", 1)[1][:-4]: N.risco_emissor(e))
        extras = [k for k in m.pos if k not in M]
        if extras:                               # moeda nossa que saiu da lista da Mesa 1
            try: M.update({k: x for k, x in N.olhar(time.time(), tuple(extras), limite=0).items() if k in extras})
            except Exception as ex: print(f"mesa 2: sem leitura de {len(extras)} moeda(s), o plantão cuida ({type(ex).__name__})", flush=True)
        r = m.volta(L["t"], M); V = m.vistas
        r["nomes"] = {k: x["nome"] for k, x in V.items()} | {k: L["M"].get(k, {}).get("nome") or N.moeda(k.split(".")[0]) for k in m.pos if k not in V}
        r["precos"] = {k: x["c"][-1] for k, x in V.items()} | {k: p["ultimo"] for k, p in m.pos.items() if k not in V}
        r["volumes"] = {k: x["v"][-1] for k, x in V.items()}
        if not (self.eu / "noite_antes.json").exists(): N.guardar_antes(self.eu, V, r["t"])
        N.completar_antes(self.eu, V, r["t"]); self.anotar(r); self.ultima = L["t"]

    def vigiar(self):
        P = precos_agora(self.m.pos); perigo = self.m.em_perigo(P)
        if perigo:
            time.sleep(60); P2 = precos_agora(self.m.pos); perigo = [k for k in self.m.em_perigo(P2) if k in perigo]; P.update(P2)
        if not perigo: return False
        a = linhas(self.diario)[-1]; r = self.m.plantao(int(time.time()), P, perigo)
        r["nomes"] = a["nomes"]; r["precos"] = a["precos"] | {k: v[0] for k, v in P.items() if k in a["precos"]}; r["volumes"] = {k: 0 for k in a["volumes"]}
        self.anotar(r); return True

    # ---------- o que a página mostra ----------
    def placar(self):
        """As duas mesas e o XRP parado, todos com US$ 1.000 na primeira reunião da Mesa 2."""
        D = linhas(self.diario); X = dict(vigia=self.visto, ts=[], m1=[], m2=[], xrp=[])
        if D:
            t0 = D[0]["t"]; um = [(r["t"], r["patrimonio"]) for r in linhas(self.saida / "noite_diario.jsonl")]
            em = lambda t: next((p for q, p in reversed(um) if q <= t), 1000.0)
            x0, p0 = D[0]["precos"][XRP], em(t0); xrp = x0; salto = max(1, len(D) // 400 + 1)
            for n, r in enumerate(D):
                xrp = r["precos"].get(XRP, xrp)
                if n % salto and n != len(D) - 1: continue
                X["ts"].append(r["t"]); X["m1"].append(round(1000 * em(r["t"]) / p0, 2)); X["m2"].append(round(r["patrimonio"], 2)); X["xrp"].append(round(1000 * xrp / x0, 2))
        gravar(self.pub / "placar.json", X)

    def painel(self):
        L = linhas(self.diario)[-1080:]; casa = self.pub / "mesa2.html"
        if not L: casa.write_text((RAIZ / "mesa2_espera.html").read_text())
        else:
            X = N.dados_vivo(self.eu, self.rede)
            for p, r in zip(X["passos"], L):
                if r.get("tipo"): p["vg"] = 1
                for q, o in zip(p["pos"].values(), r["pos"].values()): q.append(o["topo"])
            N.pagina(casa, X, "painel_mesa2_modelo.html")
        self.placar()

    def passo(self):
        """Uma olhada: reunião nova, plantão ou fila da testnet. Volta True se algo mudou."""
        agora = time.time(); L = ler(self.saida / "noite_leitura.json"); mudou = False
        if L and L["t"] > self.ultima and agora - L["t"] < 3600:
            self.reuniao(L); self.visto = agora; mudou = True
        elif self.m.pos and agora - self.visto >= PLANTAO:
            self.visto = agora; mudou = self.vigiar()
            if not mudou: gravar(self.estado, dict(caixa=self.m.caixa, pos=self.m.pos, feitos=self.m.feitos, fechados=self.m.fechados)); self.placar()
        if mudou: self.painel()
        if not self.em_dia and agora >= self.tentar and self.diario.exists():
            self.em_dia = self.rede.sincronizar(self.m, self.diario.read_text().splitlines()); self.tentar = time.time() + 600; self.painel()
        return mudou


def ao_vivo(saida, rede=None):
    d = Dupla(saida, rede); d.painel(); print("Mesa 2 pronta. Espera a próxima leitura da Mesa 1.", flush=True)
    while True:
        try: d.passo()
        except Exception as ex:                  # volta ao que está em disco e segue
            print(time.strftime("%d/%m %H:%M"), f"mesa 2: {type(ex).__name__}: {ex}", flush=True); d.carregar(); time.sleep(60)
        time.sleep(15)

"""Mesa da Noite na testnet do XRP Ledger: o que as corujas decidem vira transação de verdade, com dinheiro de teste.

O papel continua mandando: decisão e preço vêm do mercado real. Aqui a mesma ordem é repetida na testnet, na DEX, contra a conta
"mercado", que emite cópias de teste das moedas (as verdadeiras só existem na rede principal) e oferece o preço real.
Só fala com a testnet: conferir() recusa qualquer outra rede antes de assinar. Falha de rede nunca para a mesa: fica na fila."""
import hashlib
import json
import time

from xrpl.models import (AccountInfo, AccountLines, AccountSet, AccountSetAsfFlag, IssuedCurrencyAmount, Memo, OfferCancel, OfferCreate,
                         OfferCreateFlag, Payment, ServerInfo, TrustSet, Tx)
from xrpl.transaction import XRPLReliableSubmissionException, autofill_and_sign, submit_and_wait
from xrpl.utils import drops_to_xrp
from xrpl.wallet import Wallet, generate_faucet_wallet

from .xrpl_praca import TESTNET, JsonRpcClient, gotas, valor

URLS = tuple(dict.fromkeys((TESTNET, "https://testnet.xrpl-labs.com")))
EXPLORADOR = "https://testnet.xrpl.org"
FOLGA = 5                                        # XRP de teste que sobra para reserva e taxas
hexa = lambda s: s.encode().hex().upper()
memo = lambda s: [Memo(memo_type=hexa("mesa-da-noite"), memo_data=hexa(s[:800]))]


class Rede:
    def __init__(self, saida, conectar=None):
        self.arq = saida / "noite_testnet.json"; self._conectar = conectar or self.conectar
        self.e = json.loads(self.arq.read_text()) if self.arq.exists() else self.vazio()

    @staticmethod
    def vazio():
        return dict(sementes={}, inicial=None, pronto=False, passos={}, reg={}, falhas={}, conf=None, erro="")

    def salvar(self):
        t = self.arq.with_suffix(".tmp"); t.touch(mode=0o600); t.chmod(0o600); t.write_text(json.dumps(self.e)); t.replace(self.arq)

    # ---------- conversa com a rede ----------
    @staticmethod
    def conectar():
        erro = None
        for u in URLS:
            try:
                c = JsonRpcClient(u); Rede.conferir(c); return c
            except Exception as ex:
                erro = ex
        raise RuntimeError(f"testnet fora do alcance: {type(erro).__name__}: {erro}")

    @staticmethod
    def conferir(c):
        n = c.request(ServerInfo()).result["info"].get("network_id")
        if n != 1: raise RuntimeError(f"este servidor é da rede {n}, não da testnet: nada foi assinado")

    def carteira(self, n): return Wallet.from_seed(self.e["sementes"][n])

    def xrp(self, conta):
        """Saldo em XRP, ou None se a conta não existe."""
        r = self.c.request(AccountInfo(account=conta, ledger_index="validated"))
        if r.is_successful(): return float(drops_to_xrp(r.result["account_data"]["Balance"]))
        if r.result.get("error") == "actNotFound": return None
        raise RuntimeError(f"account_info: {r.result.get('error')}")

    def linhas(self):
        r = self.c.request(AccountLines(account=self.carteira("mesa").address, peer=self.carteira("mercado").address, ledger_index="validated", limit=400))
        if not r.is_successful(): raise RuntimeError(f"account_lines: {r.result.get('error')}")
        return {l["currency"]: float(l["balance"]) for l in r.result["lines"]}

    def achar(self, h):
        """Resultado de uma transação já validada, ou None."""
        r = self.c.request(Tx(transaction=h))
        if r.is_successful(): return r.result["meta"]["TransactionResult"] if r.result.get("validated") else None
        if r.result.get("error") == "txnNotFound": return None
        raise RuntimeError(f"tx: {r.result.get('error')}")

    def mandar(self, passo, tx, quem):
        """Cada passo vale uma vez só: o hash é gravado antes do envio, e um reinício confere a rede antes de assinar outra."""
        P = self.e["passos"]
        if passo in P:
            h, limite, seq = P[passo]
            for _ in range(30):
                cod = self.achar(h)
                if cod: break
                if self.c.request(ServerInfo()).result["info"]["validated_ledger"]["seq"] > limite:
                    cod = self.achar(h); break           # prazo vencido: não entra mais
                time.sleep(4)
            else:
                raise RuntimeError("transação ainda sem resposta da rede")
            if cod == "tesSUCCESS": return h, seq
            del P[passo]; self.salvar()
        s = autofill_and_sign(tx, self.c, self.carteira(quem), check_fee=True)
        P[passo] = [s.get_hash(), s.last_ledger_sequence, s.sequence]; self.salvar()
        submit_and_wait(s, self.c)                       # só volta quando o ledger validou; resultado ruim vira erro
        return s.get_hash(), s.sequence

    # ---------- montagem ----------
    def torneira(self, n):
        generate_faucet_wallet(self.c, self.carteira(n))

    def ter_xrp(self, n, precisa):
        for _ in range(15):
            if (self.xrp(self.carteira(n).address) or 0) >= precisa: return
            self.torneira(n); time.sleep(3)
        raise RuntimeError("a torneira da testnet deu pouco XRP de teste")

    def quantia(self, cod, v):
        return gotas(v) if cod == "XRP" else IssuedCurrencyAmount(currency=cod, issuer=self.carteira("mercado").address, value=valor(v))

    def confiar(self, cod):
        if cod in ("XRP", *self.e.get("linhas", ())): return
        self.mandar(f"linha.{cod}", TrustSet(account=self.carteira("mesa").address, limit_amount=self.quantia(cod, 10**15)), "mesa")
        self.e.setdefault("linhas", []).append(cod); del self.e["passos"][f"linha.{cod}"]; self.salvar()

    def preparar(self):
        """Duas contas de teste, e a mesa começa com exatamente o que a carteira de papel tem."""
        for n in ("mercado", "mesa"):
            if n not in self.e["sementes"]: self.e["sementes"][n] = Wallet.create().seed; self.salvar()   # grava antes de receber
            self.ter_xrp(n, FOLGA)
        me, eu = self.carteira("mercado").address, self.carteira("mesa").address
        self.mandar("default", AccountSet(account=me, set_flag=AccountSetAsfFlag.ASF_DEFAULT_RIPPLE), "mercado")
        S = {"USD": self.e["inicial"]["caixa"]}
        for k, q in self.e["inicial"]["pos"].items(): S[codigo(k)] = S.get(codigo(k), 0) + q
        for cod, q in S.items():
            if q <= 0: continue
            self.confiar(cod)
            if cod == "XRP" and "abre.XRP" not in self.e["passos"]: self.ter_xrp("mercado", q + 2 * FOLGA)
            h, _ = self.mandar(f"abre.{cod}", Payment(account=me, destination=eu, amount=self.quantia(cod, q), memos=memo("Mesa da Noite: saldo inicial de teste")), "mercado")
            self.e.setdefault("abertura", h)
        self.e["pronto"] = True; self.e["passos"] = {}; self.salvar()

    # ---------- ordens e atas ----------
    def negociar(self, i, o, nome):
        """O mercado oferece o preço que a mesa pagou no papel (com taxa e impacto) e a mesa aceita na hora."""
        cod, q, u = codigo(o["token"]), o.get("qtd") or o["usd"] / o["preco"], o["usd"]; compra = o["lado"] == "compra"
        me, eu, Q = self.carteira("mercado").address, self.carteira("mesa").address, self.quantia
        IOC = OfferCreateFlag.TF_IMMEDIATE_OR_CANCEL
        if not compra and cod != "XRP" and f"{i}.mesa" not in self.e["passos"]:
            tem = self.linhas().get(cod, 0.0)
            if tem <= 0: return ""
            u, q = u * min(1, tem / q), min(q, tem)
        if compra: self.confiar(cod)
        if compra and cod == "XRP" and f"{i}.mercado" not in self.e["passos"]: self.ter_xrp("mercado", q * 1.01 + 2 * FOLGA)
        a, b = Q(cod, q * 1.01), Q("USD", u * 1.01)              # 1% a mais de tamanho, mesmo preço: a mesa nunca fica sem par
        _, seq = self.mandar(f"{i}.mercado", OfferCreate(account=me, taker_gets=a if compra else b, taker_pays=b if compra else a), "mercado")
        txt = memo(f"Mesa da Noite: {'comprou' if compra else 'vendeu'} {nome}. Moeda: {o['token']}. Preço real: US$ {o['preco']:.6g}. Motivo: {o['motivo']}")
        tx = OfferCreate(account=eu, flags=IOC, taker_gets=Q("USD", u * 1.001), taker_pays=Q(cod, q), memos=txt) if compra else \
            OfferCreate(account=eu, flags=IOC | OfferCreateFlag.TF_SELL, taker_gets=Q(cod, q), taker_pays=Q("USD", u * .999), memos=txt)
        try:
            h, _ = self.mandar(f"{i}.mesa", tx, "mesa")
        except XRPLReliableSubmissionException as ex:
            if "LastLedgerSequence" not in str(ex):              # a rede recusou: tira a oferta e recomeça na próxima
                self.mandar(f"{i}.fim", OfferCancel(account=me, offer_sequence=seq), "mercado"); self.limpar(i)
            raise
        self.mandar(f"{i}.fim", OfferCancel(account=me, offer_sequence=seq), "mercado")
        return h

    def limpar(self, i):
        for k in [k for k in self.e["passos"] if k.startswith(f"{i}.")]: del self.e["passos"][k]
        self.salvar()

    def registrar(self, bruto):
        r = json.loads(bruto); t = str(r["t"]); g = self.e["reg"].setdefault(t, dict(od=[]))
        if g.get("ata"): return
        if r["t"] > self.e["inicial"]["t"]:                      # as ordens de antes já estão no saldo inicial
            for n, o in enumerate(r["ordens"]):
                if n < len(g["od"]): continue
                i = f"{t}.{n}"
                try:
                    h = self.negociar(i, o, r["nomes"].get(o["token"], o["token"]))
                except XRPLReliableSubmissionException as ex:
                    if "LastLedgerSequence" in str(ex): raise
                    self.e["falhas"][i] = self.e["falhas"].get(i, 0) + 1
                    if self.e["falhas"][i] < 3: self.salvar(); raise
                    h = ""                                       # três recusas: segue sem ela, e a conferência acusa a diferença
                g["od"].append(h); self.limpar(i)
        ata = dict(reuniao=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(r["t"])), patrimonio=round(r["patrimonio"], 2),
                   ordens=[f"{o['lado']} {r['nomes'].get(o['token'], o['token'])} {o['usd']:.2f}" for o in r["ordens"]],
                   carteira=[r["nomes"].get(k, k) for k in r["pos"]], sha256=hashlib.sha256(bruto.encode()).hexdigest())
        h, _ = self.mandar(f"{t}.ata", AccountSet(account=self.carteira("mesa").address, memos=memo(json.dumps(ata, ensure_ascii=False))), "mesa")
        g["ata"] = h; self.limpar(t)

    def comparar(self, m):
        """A carteira na rede tem o mesmo que a de papel?"""
        L = self.linhas(); S = {"USD": m.caixa}
        for k, p in m.pos.items(): S[codigo(k)] = S.get(codigo(k), 0) + p["qtd"]
        ok = all(abs(L.get(c, 0) - q) <= max(q * .005, .05 if c == "USD" else 0) for c, q in S.items() if c != "XRP")
        if "XRP" in S: ok = ok and (self.xrp(self.carteira("mesa").address) or 0) >= S["XRP"]
        self.e["conf"] = dict(ok=bool(ok), usd=round(L.get("USD", 0), 2)); self.salvar()

    def sincronizar(self, m, linhas):
        """Põe a rede em dia com o diário. Volta True quando não sobrou nada na fila."""
        if not linhas: return True
        try:
            self.c = self._conectar(); self.conferir(self.c)
            if self.e["pronto"] and self.xrp(self.carteira("mesa").address) is None:
                time.sleep(20)
                if self.xrp(self.carteira("mesa").address) is None:   # a testnet foi zerada, como acontece de tempos em tempos
                    print("testnet: a rede foi reiniciada, criando contas novas", flush=True); self.e = self.vazio()
            if not self.e["inicial"]:
                self.e["inicial"] = dict(t=json.loads(linhas[-1])["t"], caixa=m.caixa, pos={k: p["qtd"] for k, p in m.pos.items()}); self.salvar()
            if not self.e["pronto"]: self.preparar()
            for x in linhas:
                if json.loads(x)["t"] >= self.e["inicial"]["t"]: self.registrar(x)
            self.comparar(m); self.e["erro"] = ""; self.salvar()
            print(f"testnet: em dia, conta {self.carteira('mesa').address}", flush=True); return True
        except Exception as ex:
            self.e["erro"] = type(ex).__name__; self.salvar()
            print(f"testnet: ficou na fila, tento de novo em 10 minutos ({type(ex).__name__}: {ex})", flush=True); return False

    def painel(self):
        """Só o que é público. As sementes nunca saem do arquivo."""
        e = self.e; tem = lambda n: self.carteira(n).address if n in e["sementes"] else ""
        return dict(site=EXPLORADOR, conta=tem("mesa"), mercado=tem("mercado"), pronto=e["pronto"], erro=bool(e["erro"]), conf=e["conf"],
                    abertura=e.get("abertura", ""), reg=e["reg"])


def codigo(k):
    return k.split(".")[0]

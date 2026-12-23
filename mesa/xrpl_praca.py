"""Praça real: pool AMM nativo do XRP Ledger. Testnet é o padrão; mainnet só passa por mesa/travas.py."""
import asyncio
import json
import os
import time
import urllib.request
from decimal import Decimal, ROUND_DOWN

import httpx
from xrpl.clients import JsonRpcClient as _JsonRpcClient, XRPLRequestFailureException
from xrpl.models import (AccountInfo, AccountLines, AccountSet, AccountSetAsfFlag, AMMCreate, AMMInfo, IssuedCurrency,
                         IssuedCurrencyAmount, OfferCreate, OfferCreateFlag, Payment, ServerInfo, TrustSet, Tx, XRP)
from xrpl.transaction import XRPLReliableSubmissionException, autofill_and_sign, submit_and_wait
from xrpl.utils import drops_to_xrp, get_balance_changes, xrp_to_drops
from xrpl.wallet import Wallet

TESTNET = os.environ.get("MESA_TESTNET_URL") or "https://s.altnet.rippletest.net:51234"
MAINNET = "https://xrplcluster.com"
REDE = {MAINNET: 0, TESTNET: 1}          # se alguém apontar a testnet para a mainnet, conferir_rede recusa
OCUPADO = {"tooBusy", "slowDown", "noNetwork", "noCurrent", "noClosed"}
RLUSD = IssuedCurrency(currency="524C555344000000000000000000000000000000", issuer="rMxCKbEDwqr76QuheSUMdEGf4B9xJ8m5De")


class JsonRpcClient(_JsonRpcClient):
    """Servidor público cai e limita pedidos. Repetir é seguro até no envio: a transação já está assinada,
    com número de sequência fixo, e o ledger só aceita o mesmo hash uma vez."""
    esperas = (1, 2, 4, 8)

    async def _request_impl(self, request, **k):
        for espera in (*self.esperas, None):
            try:
                r = await super()._request_impl(request, **k)
                if r.is_successful() or r.result.get("error") not in OCUPADO:
                    return r
                erro = XRPLRequestFailureException(r.result)
            except (httpx.TransportError, XRPLRequestFailureException) as ex:
                erro = ex
            if espera is None:
                raise erro
            await asyncio.sleep(espera)


def valor(x):
    """Token no XRPL aceita até 15 dígitos significativos."""
    d = Decimal(str(x))
    return format(d.quantize(Decimal(1).scaleb(d.adjusted() - 11), ROUND_DOWN).normalize(), "f")


def gotas(x):
    return xrp_to_drops(Decimal(str(x)).quantize(Decimal("0.000001"), ROUND_DOWN))


def conferir_rede(cliente, url):
    """Garante que o servidor é mesmo da rede esperada antes de assinar qualquer coisa."""
    info = cliente.request(ServerInfo()).result["info"]
    if info.get("network_id", 0) != REDE[url]:
        raise RuntimeError(f"servidor responde pela rede {info.get('network_id')}, esperado {REDE[url]}")


def kraken_diario():
    """Histórico diário de XRP/USD. A última linha é o dia em andamento e fica de fora."""
    req = urllib.request.Request("https://api.kraken.com/0/public/OHLC?pair=XRPUSD&interval=1440", headers={"User-Agent": "mesa-xrpl"})
    r = json.load(urllib.request.urlopen(req, timeout=20))
    if r["error"]:
        raise RuntimeError(r["error"])
    linhas = next(v for k, v in r["result"].items() if k != "last")
    return [float(x[4]) for x in linhas[:-1]], float(linhas[-1][4])


class PoolXRPL:
    def __init__(self, cliente, carteira, token, referencia, teto_usd, xrp_fora=0.0):
        """referencia: função que devolve (preço, idade em segundos) de uma fonte independente do pool.
        xrp_fora: XRP da carteira que a mesa não pode usar (reserva da conta e taxas)."""
        self.c, self.w, self.token, self.ref = cliente, carteira, token, referencia
        self.teto, self.fora = teto_usd, xrp_fora

    def pool(self):
        a = self.c.request(AMMInfo(asset=XRP(), asset2=self.token)).result["amm"]
        x, y = a["amount"], a["amount2"]
        if isinstance(x, dict):
            x, y = y, x
        return float(drops_to_xrp(x)), float(y["value"]), a["trading_fee"] / 100_000

    def saldos(self):
        ai = self.c.request(AccountInfo(account=self.w.address, ledger_index="validated")).result["account_data"]
        ls = self.c.request(AccountLines(account=self.w.address, peer=self.token.issuer, ledger_index="validated")).result["lines"]
        usd = sum(float(l["balance"]) for l in ls if l["currency"] == self.token.currency)
        return max(0.0, float(drops_to_xrp(ai["Balance"])) - self.fora), usd

    def estado(self):
        px, py, self.taxa = self.pool()
        self.px, self.py = px, py
        xrp, usd = self.saldos()
        ref, idade = self.ref()
        e = dict(usd=usd, xrp=xrp, preco=py / px, referencia=ref, idade_s=idade)
        if usd + xrp * e["preco"] > self.teto:
            raise RuntimeError("carteira acima do teto de capital da mesa: retire o excedente antes de continuar")
        return e

    def slippage(self, lado, usd):
        p = self.py / self.px
        if lado == "compra":
            e = usd * (1 - self.taxa); return 1 - self.px * e / (self.py + e) * p / usd
        x = usd / p * (1 - self.taxa); return 1 - self.py * x / (self.px + x) / usd

    def montar(self, ordem, max_slippage):
        """Ordem imediata com preço-limite: executa agora até o limite e cancela o resto."""
        p = self.py / self.px
        x = ordem.usd / p
        if ordem.lado == "compra":
            return OfferCreate(account=self.w.address, flags=OfferCreateFlag.TF_IMMEDIATE_OR_CANCEL,
                               taker_gets=self.quantia(ordem.usd), taker_pays=gotas(x * (1 - max_slippage)))
        return OfferCreate(account=self.w.address, flags=OfferCreateFlag.TF_IMMEDIATE_OR_CANCEL | OfferCreateFlag.TF_SELL,
                           taker_gets=gotas(x), taker_pays=self.quantia(ordem.usd * (1 - max_slippage)))

    def quantia(self, v):
        return IssuedCurrencyAmount(currency=self.token.currency, issuer=self.token.issuer, value=valor(v))

    def executar(self, ordem, max_slippage):
        p = self.py / self.px
        r = enviar(self.c, self.montar(ordem, max_slippage), self.w, aceitar=("tecKILLED",))
        if r is None:
            return dict(xrp=0.0, usd=0.0, custo=0.0)
        xrp = usd = 0.0
        for m in get_balance_changes(r["meta"]):
            if m["account"] == self.w.address:
                for b in m["balances"]:
                    if b["currency"] == "XRP":
                        xrp = float(b["value"])
                    elif b["currency"] == self.token.currency:
                        usd = float(b["value"])
        taxa_rede = float(drops_to_xrp(r["tx_json"]["Fee"]))
        if not usd:
            return dict(xrp=0.0, usd=0.0, custo=taxa_rede * p, tx=r["hash"])
        xrp += taxa_rede                       # separa a taxa da rede da troca
        custo = (abs(usd) - xrp * p if usd < 0 else -xrp * p - usd) + taxa_rede * p
        return dict(xrp=abs(xrp), usd=abs(usd), custo=custo, tx=r["hash"])


def enviar(c, tx, w, aceitar=(), tentativas=3):
    """Assina, envia e só volta quando o ledger validou. Guarda o resultado que está no ledger, não o previsto."""
    for n in range(tentativas):
        assinada = autofill_and_sign(tx, c, w, check_fee=True)
        try:
            return submit_and_wait(assinada, c).result
        except XRPLReliableSubmissionException as ex:  # a biblioteca lança erro para todo resultado que não é sucesso
            if any(x in str(ex) for x in aceitar):
                return None                             # ex.: tecKILLED, a ordem não achou preço dentro do limite
            if "LastLedgerSequence" not in str(ex) or n == tentativas - 1:
                raise
        # Prazo vencido. Antes de assinar outra, confere pelo hash se a primeira não entrou por outro servidor.
        time.sleep(8)
        r = c.request(Tx(transaction=assinada.get_hash()))
        if r.is_successful():
            cod = r.result["meta"]["TransactionResult"] if r.result.get("validated") else "ainda sem validação"
            if cod == "tesSUCCESS":
                return r.result
            if cod in aceitar:
                return None
            raise XRPLReliableSubmissionException(f"Transaction failed: {cod}")
        if r.result.get("error") != "txnNotFound":     # sem certeza, não arrisca mandar duas vezes
            raise XRPLRequestFailureException(r.result)


# ---------- montagem do campo de provas na testnet ----------

def conferir_testnet():
    """Só leitura: a VPS alcança a testnet, é a rede certa e o ledger está andando?"""
    c = JsonRpcClient(TESTNET); conferir_rede(c, TESTNET)
    seq = lambda: c.request(ServerInfo()).result["info"]["validated_ledger"]["seq"]
    a = seq(); time.sleep(12); b = seq()
    if b <= a:
        raise RuntimeError("o ledger da testnet não avançou em 12 segundos: tente mais tarde")
    return f"testnet ok em {TESTNET}, ledger {b}"


def torneira(c, esperas=(15, 60, 180)):
    """A torneira pública limita pedidos por IP. Espera e tenta de novo antes de desistir."""
    from xrpl.wallet import generate_faucet_wallet
    for espera in (*esperas, None):
        try:
            return generate_faucet_wallet(c)
        except Exception as ex:
            if espera is None:
                raise RuntimeError(f"a torneira da testnet recusou: {ex}. Tente de novo em algumas horas") from ex
            print(f"torneira recusou ({type(ex).__name__}), nova tentativa em {espera}s", flush=True); time.sleep(espera)


def preparar_testnet(arquivo, preco, torneiras=6):
    """Cria emissor, pool, mercado e trader com dinheiro de teste. Nada aqui tem valor."""
    c = JsonRpcClient(TESTNET); conferir_rede(c, TESTNET)
    W = {n: torneira(c) for n in ("emissor", "pool", "mercado", "trader")}
    tok = IssuedCurrency(currency="USD", issuer=W["emissor"].address)
    for i in range(torneiras):                                   # junta XRP de teste para dar profundidade
        try:
            extra = torneira(c, esperas=(15,))
        except RuntimeError as ex:                              # o reforço é opcional: segue com pool menor
            print(f"pool fica menor: {ex}", flush=True); break
        s = float(drops_to_xrp(c.request(AccountInfo(account=extra.address, ledger_index="validated")).result["account_data"]["Balance"]))
        enviar(c, Payment(account=extra.address, destination=W["pool" if i % 2 == 0 else "mercado"].address, amount=gotas(s - 2)), extra)
    enviar(c, AccountSet(account=W["emissor"].address, set_flag=AccountSetAsfFlag.ASF_DEFAULT_RIPPLE), W["emissor"])
    q = lambda v: IssuedCurrencyAmount(currency="USD", issuer=tok.issuer, value=valor(v))
    saldo = lambda n: float(drops_to_xrp(c.request(AccountInfo(account=W[n].address, ledger_index="validated")).result["account_data"]["Balance"]))
    lado_xrp = saldo("pool") - 5
    capital = lado_xrp * preco * 0.008                           # trader pequeno perto do pool
    for n, v in (("pool", lado_xrp * preco), ("mercado", lado_xrp * preco * 20), ("trader", capital)):
        enviar(c, TrustSet(account=W[n].address, limit_amount=q(10**9)), W[n])
        enviar(c, Payment(account=tok.issuer, destination=W[n].address, amount=q(v)), W["emissor"])
    enviar(c, AMMCreate(account=W["pool"].address, amount=gotas(lado_xrp), amount2=q(lado_xrp * preco), trading_fee=300), W["pool"])
    arquivo.write_text(json.dumps(dict(sementes={n: w.seed for n, w in W.items()}, emissor=tok.issuer, capital=capital,
                                       xrp_fora=saldo("trader"))))
    arquivo.chmod(0o600)
    return capital


def empurrar_mercado(c, w, token, preco, inventario_xrp):
    """O robô 'mercado' leva o pool até o preço histórico da barra, para a mesa negociar contra movimento real."""
    q = lambda v: IssuedCurrencyAmount(currency=token.currency, issuer=token.issuer, value=valor(v))
    n = inventario_xrp
    # duas ordens com o mesmo limite: só a do lado certo encontra preço melhor e executa
    for tx in (OfferCreate(account=w.address, flags=OfferCreateFlag.TF_IMMEDIATE_OR_CANCEL, taker_gets=q(n * preco), taker_pays=gotas(n)),
               OfferCreate(account=w.address, flags=OfferCreateFlag.TF_IMMEDIATE_OR_CANCEL, taker_gets=gotas(n), taker_pays=q(n * preco))):
        enviar(c, tx, w, aceitar=("tecKILLED", "tecUNFUNDED_OFFER"))


def rodar_testnet(arquivo, precos, datas, inicio, barras, intervalo, saida):
    from .mesa import Mesa
    from .risco import Constituicao, Risco
    cfg = json.loads(arquivo.read_text())
    c = JsonRpcClient(TESTNET); conferir_rede(c, TESTNET)
    token = IssuedCurrency(currency="USD", issuer=cfg["emissor"])
    W = {n: Wallet.from_seed(s) for n, s in cfg["sementes"].items()}
    agora = {}
    praca = PoolXRPL(c, W["trader"], token, lambda: (agora["p"], time.time() - agora["t"]), 10**9, cfg["xrp_fora"])
    regras = Constituicao(min_ordem_usd=cfg["capital"] * 0.005)
    mesa = Mesa(praca, risco=Risco(regras))
    for i in range(inicio - 120, inicio):
        mesa.chefe.decidir(precos[i - 119:i])
    erros = 0
    with saida.open("w") as f:
        for i in range(inicio, inicio + barras):
            try:
                inv = max(1.0, float(drops_to_xrp(c.request(AccountInfo(account=W["mercado"].address, ledger_index="validated")).result["account_data"]["Balance"])) - 5)
                empurrar_mercado(c, W["mercado"], token, precos[i], inv)
                agora.update(p=precos[i], t=time.time())
                r = mesa.volta(datas[i], precos[i - 119:i])
            except Exception as ex:                              # registra e segue: o laudo conta as falhas
                erros += 1; r = dict(data=datas[i], acao="erro", erro=f"{type(ex).__name__}: {ex}")
            f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush()
            print(r["data"], r["acao"], r.get("risco", ""), r.get("erro", ""), r.get("tx", "")[:12], flush=True)
            time.sleep(intervalo)
    return erros


def laudo_testnet(diario, capital):
    L = [json.loads(x) for x in diario.read_text().splitlines()]
    ok = [x for x in L if x["acao"] != "erro"]
    O = [x for x in ok if x.get("usd")]
    pior = max((x["custo"] / x["usd"] for x in O), default=1.0)
    crit = {
        "barras": ("Pelo menos 60 barras completas", len(ok) >= 60),
        "ordens": ("Pelo menos 15 ordens validadas no ledger", len(O) >= 15),
        "erros": ("No máximo 2% de barras com erro", len(L) > 0 and 1 - len(ok) / len(L) <= 0.02),
        "custo": ("Nenhuma ordem custou mais de 1,2%", pior <= 0.012),
        "teto": ("Exposição nunca passou de 85%", all(x["exposicao"] <= 0.85 for x in ok)),
    }
    return dict(barras=len(L), ordens=len(O), pior_custo=pior, criterios={k: dict(texto=a, passou=bool(b)) for k, (a, b) in crit.items()},
                aprovado=all(b for _, b in crit.values()))

import json
import math
import random
import re
from pathlib import Path

import httpx
import pytest
from xrpl.clients import JsonRpcClient as Base
from xrpl.models import Payment, ServerInfo
from xrpl.models.response import Response, ResponseStatus
from xrpl.transaction import XRPLReliableSubmissionException, sign
from xrpl.wallet import Wallet

from mesa import lp, travas, xrpl_praca as X


def resp(**r):
    return Response(status=ResponseStatus.ERROR if "error" in r else ResponseStatus.SUCCESS, result=r)


# ---------- rede pública instável ----------
def test_cliente_insiste_e_depois_desiste(monkeypatch):
    fila = [httpx.ConnectTimeout("caiu"), resp(error="tooBusy"), resp(info={"network_id": 1})]
    async def falso(self, request, **k):
        r = fila.pop(0) if fila else httpx.ConnectTimeout("caiu")
        if isinstance(r, Exception): raise r
        return r
    monkeypatch.setattr(Base, "_request_impl", falso); monkeypatch.setattr(X.JsonRpcClient, "esperas", (0, 0))
    c = X.JsonRpcClient(X.TESTNET)
    assert c.request(ServerInfo()).result["info"]["network_id"] == 1
    with pytest.raises(httpx.ConnectTimeout): c.request(ServerInfo())


def test_cliente_nao_insiste_em_erro_de_verdade(monkeypatch):
    n = []
    async def falso(self, request, **k): n.append(1); return resp(error="actNotFound")
    monkeypatch.setattr(Base, "_request_impl", falso)
    assert X.JsonRpcClient(X.TESTNET).request(ServerInfo()).result["error"] == "actNotFound" and len(n) == 1


@pytest.fixture
def envio(monkeypatch):
    """Primeira transação vence o prazo; o teste escolhe o que a consulta pelo hash responde."""
    w = Wallet.create(); e = dict(assinadas=0, w=w, tx=Payment(account=w.address, destination=Wallet.create().address, amount="1"))
    def assina(tx, c, w, check_fee=True):
        e["assinadas"] += 1; return sign(Payment.from_dict({**tx.to_dict(), "fee": "12", "sequence": e["assinadas"], "last_ledger_sequence": 9}), w)
    def manda(tx, c):
        if e["assinadas"] == 1: raise XRPLReliableSubmissionException("The latest validated ledger sequence 10 is greater than LastLedgerSequence 9")
        return resp(hash="SEGUNDA")
    class C:
        def request(self, q): return e["consulta"]
    e["c"] = C(); monkeypatch.setattr(X, "autofill_and_sign", assina); monkeypatch.setattr(X, "submit_and_wait", manda); monkeypatch.setattr(X.time, "sleep", lambda s: None)
    return e


def test_prazo_vencido_reenvia_so_se_a_primeira_nao_entrou(envio):
    envio["consulta"] = resp(error="txnNotFound")
    assert X.enviar(envio["c"], envio["tx"], envio["w"])["hash"] == "SEGUNDA" and envio["assinadas"] == 2


def test_prazo_vencido_nao_duplica_ordem_que_entrou(envio):
    envio["consulta"] = resp(hash="PRIMEIRA", validated=True, meta={"TransactionResult": "tesSUCCESS"})
    assert X.enviar(envio["c"], envio["tx"], envio["w"])["hash"] == "PRIMEIRA" and envio["assinadas"] == 1


def test_na_duvida_nao_reenvia(envio):
    envio["consulta"] = resp(error="internal")
    with pytest.raises(Exception): X.enviar(envio["c"], envio["tx"], envio["w"])
    assert envio["assinadas"] == 1


# ---------- liquidez ----------
def test_conta_do_lp_bate_com_um_pool_troca_a_troca():
    """Milhares de trocas aleatórias com taxa: o valor da cota tem que ser raiz do preço vezes crescimento por LP token."""
    rnd = random.Random(3); x, y = 1000.0, 2000.0; cotas = math.sqrt(x * 1e6 * y); p0 = y / x; v0 = 2 * y
    for _ in range(5000):
        if rnd.random() < .5:
            e = y * rnd.uniform(0, .02); s = x * e * .997 / (y + e * .997); y += e; x -= s
        else:
            e = x * rnd.uniform(0, .02); s = y * e * .997 / (x + e * .997); x += e; y -= s
        if rnd.random() < .05:                     # depósito proporcional não pode parecer renda
            k = 1 + rnd.uniform(0, .3); x *= k; y *= k; cotas *= k; v0 *= k
    g = lp.por_lp(dict(xrp=x, rlusd=y, lp=cotas))
    assert g > 1.05 and 2 * y / v0 == pytest.approx(math.sqrt(y / x / p0) * g, rel=1e-9)


def test_curvas_de_lp():
    P = [1 + .5 * math.sin(i / 20) for i in range(366)]; P[-1] = P[0]
    assert lp.curva_lp(P, 0, 0)[-1] == pytest.approx(1) and lp.curva_lp(P, .1, 0)[-1] == pytest.approx(math.exp(.1))
    assert min(lp.curva_parada([1.0, 1e-9, 1e-9], 0)) == pytest.approx(.5)
    m = lp.renda_minima(lp.trecho(lp.VIDA), lambda c: c[-1] > 1)
    assert lp.curva_lp(lp.trecho(lp.VIDA), m)[-1] == pytest.approx(1, abs=1e-6)


def test_medir_anda_ate_a_criacao(monkeypatch, tmp_path):
    topo, nasceu, dia = 108_000_000, 106_000_000, 86400 / 3.88
    def servidor(m, **p):
        n = topo if p["ledger_index"] == "validated" else p["ledger_index"]
        if m == "ledger": return dict(ledger_index=n, ledger=dict(close_time=int(850_000_000 - (topo - n) * 3.88)))
        if n < nasceu: return dict(error="actNotFound")
        g = 1 + (n - nasceu) / dia / 1000
        return dict(amm=dict(amount=str(4 * 10**12), amount2=dict(value="1000000"), lp_token=dict(value=repr(2e9 / g)), trading_fee=315))
    monkeypatch.setattr(lp, "perguntar", servidor); monkeypatch.setattr(lp, "FOTOS", tmp_path / "f.csv"); monkeypatch.setattr(lp.time, "sleep", lambda s: None)
    lp.medir(7); F = lp.fotos()
    assert len(F) == 13 and [f["data"] for f in F] == sorted(f["data"] for f in F) and lp.por_lp(F[0]) < 1.01 < lp.por_lp(F[-1])


def test_estudo_de_lp_nao_assina_nem_abre_a_mainnet(tmp_path):
    fonte = Path(lp.__file__).read_text()
    assert not re.search(r"import.*(xrpl|Wallet)|MESA_SEMENTE|submit", fonte)
    (tmp_path / "laudo_lp.json").write_text(json.dumps(dict(aprovado=True, codigo=travas.impressao(), criterios={})))
    assert len(travas.pendencias({}, tmp_path)) == 5


def test_preparar_monta_o_campo_de_provas(monkeypatch, tmp_path):
    """Ledger de mentira com saldos: todas as transações têm que serializar e o trader nasce com 0,8% do pool."""
    from xrpl.core.binarycodec import encode
    S, tipos = {}, []
    class C:
        def request(self, q):
            return resp(info={"network_id": 1}) if q.method.value == "server_info" else resp(account_data={"Balance": str(S[q.account])})
    def torneira(c, esperas=()):
        if len(S) >= 8: raise RuntimeError("limite")             # a torneira seca no meio: o pool só fica menor
        w = Wallet.create(); S[w.address] = 100_000_000; return w
    def envia(c, tx, w, aceitar=()):
        encode(sign(tx.__class__.from_dict({**tx.to_dict(), "fee": "200000", "sequence": 1}), w).to_xrpl()); tipos.append(tx.transaction_type.value)
        if tipos[-1] == "Payment" and isinstance(tx.amount, str):
            S[w.address] -= int(tx.amount); S[tx.destination] += int(tx.amount)
    monkeypatch.setattr(X, "JsonRpcClient", lambda u: C()); monkeypatch.setattr(X, "torneira", torneira); monkeypatch.setattr(X, "enviar", envia)
    cap = X.preparar_testnet(tmp_path / "c.json", 1.0)
    cfg = json.loads((tmp_path / "c.json").read_text())
    assert tipos[-1] == "AMMCreate" and tipos.count("TrustSet") == 3 and set(cfg["sementes"]) == {"emissor", "pool", "mercado", "trader"}
    assert cap == pytest.approx((100 + 2 * 98 - 5) * .008) and (tmp_path / "c.json").stat().st_mode & 0o77 == 0

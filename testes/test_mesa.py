import json
import math
import random

import pytest
from xrpl.core.binarycodec import encode
from xrpl.models import IssuedCurrency
from xrpl.transaction import sign
from xrpl.wallet import Wallet

from mesa import travas, xrpl_praca as X
from mesa.mesa import Mesa
from mesa.risco import Constituicao, Ordem, Risco
from mesa.simulador import PoolSimulado
from mesa.validacao import PERIODOS, dados, rodar


def av(r, o, **k):
    b = dict(patrimonio=1000, xrp_usd=400, caixa_usd=600, slippage=lambda l, u: 0.004, preco=1.0, referencia=1.0)
    return r.avaliar(o, **{**b, **k})


# ---------- constituição ----------
def test_nunca_alavanca_nem_vende_a_descoberto():
    rnd = random.Random(1)
    for _ in range(5000):
        x, c = rnd.uniform(0, 1000), rnd.uniform(0, 1000)
        r = Risco(); r.trava = rnd.choice([0, 0, 5])
        ok, _ = av(r, Ordem(rnd.choice(["compra", "venda"]), rnd.uniform(0, 5000)), patrimonio=x + c + 1e-9, xrp_usd=x, caixa_usd=c)
        if ok and ok.lado == "compra":
            assert ok.usd <= c + 1e-6 and x + ok.usd <= 0.8 * (x + c) + 1e-6
        if ok and ok.lado == "venda":
            assert ok.usd <= x + 1e-6


@pytest.mark.parametrize("k", [dict(slippage=lambda l, u: 0.02), dict(preco=1.05), dict(idade_s=999), dict(preco=float("nan")),
                               dict(referencia=0), dict(patrimonio=-1)])
def test_vetos(k):
    assert av(Risco(), Ordem("compra", 100), **k)[0] is None


def test_queda_trava_zera_e_na_mainnet_nao_destrava():
    r = Risco(destrava_sozinho=False)
    r.nova_barra(1000); r.nova_barra(950); r.nova_barra(900); assert "travar" in r.nova_barra(790)
    assert av(r, Ordem("compra", 50))[0] is None and av(r, Ordem("venda", 400))[0].usd == 400
    for _ in range(100):
        r.nova_barra(5000)
    assert r.trava


def test_perda_no_dia_pausa_compras():
    r = Risco(); r.nova_barra(1000); r.nova_barra(910)
    assert av(r, Ordem("compra", 50))[0] is None and av(r, Ordem("venda", 50))[0]


def test_saida_em_fatias_quando_o_pool_e_raso():
    r = Risco(); r.trava = 5
    ok, nota = av(r, Ordem("venda", 400), slippage=lambda l, u: u / 10000)
    assert ok.usd == 100 and "fatias" in nota


# ---------- simulador e backtest ----------
def test_dinheiro_so_some_em_custo():
    p = PoolSimulado(); p.mercado(0.8); rnd = random.Random(2); custo = 0
    for _ in range(300):
        e = p.estado(); lado = "compra" if rnd.random() < .5 else "venda"
        lim = e["usd"] if lado == "compra" else e["xrp"] * e["preco"]
        if lim > 10:
            custo += p.executar(Ordem(lado, rnd.uniform(1, lim * .5)), 1)["custo"]
    assert p.usd + p.xrp * 0.8 + custo == pytest.approx(1000, rel=1e-9)


def test_nao_ve_o_futuro():
    """Mudar o preço de amanhã não pode mudar nada do que foi decidido até hoje."""
    from mesa import validacao as v
    D, P = dados(); corte = D.index("2023-06-01"); orig = v.dados
    a = rodar(("2023-01-01", "2023-08-01"))[1]
    try:
        v.dados = lambda: (D, P[:corte] + [x * 3 for x in P[corte:]])
        b = rodar(("2023-01-01", "2023-08-01"))[1]
    finally:
        v.dados = orig
    n = corte - D.index("2023-01-01")
    assert a[:n] == b[:n] and a[n]["votos"] == b[n]["votos"] and a[n + 1]["votos"] != b[n + 1]["votos"]


def test_controle_positivo_vidente_ganha():
    """Se nem quem conhece o futuro ganhasse, o simulador estaria quebrado."""
    V = PERIODOS["validacao"]; D, P = dados(); a, b = D.index(V[0]), D.index(V[1])
    assert rodar(V, alvos=[float(P[i + 1] > P[i]) for i in range(a, b + 1)])[0]["sharpe"] > 2


# ---------- XRPL, com um ledger de mentira ----------
class Resp:
    def __init__(self, r): self.result = r


class LedgerFalso:
    """Imita o que a mesa usa do XRPL: saldos, pool AMM, ordem imediata com preço-limite e metadados."""
    def __init__(self, emissor, pool, rede=1):
        self.em, self.x, self.y, self.rede, self.xrp, self.usd, self.fee, self.n = emissor, *pool, rede, {}, {}, 0.003, 0

    def request(self, q):
        m = q.method.value
        if m == "server_info": return Resp({"info": {"network_id": self.rede}})
        if m == "amm_info": return Resp({"amm": {"amount": str(int(self.x * 1e6)), "amount2": {"value": str(self.y)}, "trading_fee": 300}})
        if m == "account_info": return Resp({"account_data": {"Balance": str(int(self.xrp[q.account] * 1e6))}})
        if m == "account_lines": return Resp({"lines": [{"currency": "USD", "balance": str(self.usd[q.account])}]})

    def enviar(self, c, tx, w, aceitar=()):
        encode(sign(tx.__class__.from_dict({**tx.to_dict(), "fee": "12", "sequence": 1}), w).to_xrpl())   # serializa e assina de verdade
        g, p = tx.taker_gets, tx.taker_pays; a = w.address; f = 1 - self.fee
        compra = not isinstance(g, str)
        lim = float(g.value) / (int(p) / 1e6) if compra else float(p.value) / (int(g) / 1e6)
        k = self.x * self.y
        if compra:     # gasta até o preço marginal chegar ao limite
            max_e = (math.sqrt(k * lim * f) - self.y) / f
            e = min(float(g.value), self.usd[a], max_e)
            sai = lambda e: self.x * e * f / (self.y + e * f)
            if e > 0 and sai(e) > int(p) / 1e6: e = (lambda q: self.y * q / (self.x - q) / f)(int(p) / 1e6)
            dx, dy = (sai(e), -e) if e > 1e-9 else (0, 0)
        else:
            max_e = (math.sqrt(k * f / lim) - self.x) / f
            e = min(int(g) / 1e6, self.xrp[a], max_e)
            dx, dy = (-e, self.y * e * f / (self.x + e * f)) if e > 1e-9 else (0, 0)
        if not dx: return None
        self.x -= dx; self.y -= dy; self.n += 1
        ax, ay = self.xrp[a], self.usd[a]; self.xrp[a] += dx - 12e-6; self.usd[a] += dy
        baixo = int.from_bytes(__import__("xrpl").core.addresscodec.decode_classic_address(a), "big") < int.from_bytes(__import__("xrpl").core.addresscodec.decode_classic_address(self.em), "big")
        s = 1 if baixo else -1; lo, hi = (a, self.em) if baixo else (self.em, a)
        b = lambda v: {"currency": "USD", "issuer": "rrrrrrrrrrrrrrrrrrrrBZbvji", "value": repr(round(s * v, 12))}
        return {"hash": f"{self.n:064X}", "tx_json": {"Fee": "12"}, "meta": {"TransactionIndex": 0, "TransactionResult": "tesSUCCESS", "AffectedNodes": [
            {"ModifiedNode": {"LedgerEntryType": "AccountRoot", "LedgerIndex": "0" * 64, "FinalFields": {"Account": a, "Balance": str(round(self.xrp[a] * 1e6))}, "PreviousFields": {"Balance": str(round(ax * 1e6))}}},
            {"ModifiedNode": {"LedgerEntryType": "RippleState", "LedgerIndex": "1" * 64, "FinalFields": {"Balance": b(self.usd[a]), "LowLimit": {"currency": "USD", "issuer": lo, "value": "0"}, "HighLimit": {"currency": "USD", "issuer": hi, "value": "0"}}, "PreviousFields": {"Balance": b(ay)}}}]}}


@pytest.fixture
def falso(monkeypatch):
    em, tr, me = (Wallet.create() for _ in range(3)); L = LedgerFalso(em.address, (300, 300))
    L.xrp = {tr.address: 100.0, me.address: 300.0}; L.usd = {tr.address: 2.4, me.address: 6000.0}
    monkeypatch.setattr(X, "enviar", L.enviar); monkeypatch.setattr(X, "JsonRpcClient", lambda u: L); monkeypatch.setattr(X.time, "sleep", lambda s: None)
    return L, em, tr, me


def test_compra_e_venda_batem_com_o_ledger(falso):
    L, em, tr, _ = falso; tok = IssuedCurrency(currency="USD", issuer=em.address)
    p = X.PoolXRPL(L, tr, tok, lambda: (1.0, 0), 100, 100); p.estado()
    r = p.executar(Ordem("compra", 1.0), 0.01)
    assert r["usd"] == pytest.approx(1, rel=.011) and 0 < r["custo"] < 0.01 and L.usd[tr.address] == pytest.approx(2.4 - r["usd"])
    e = p.estado(); r = p.executar(Ordem("venda", e["xrp"] * e["preco"]), 0.01)
    assert r["xrp"] == pytest.approx(e["xrp"], rel=1e-5) and 0 < r["custo"] < 0.01


def test_volta_completa_de_testnet_no_ledger_falso(falso, tmp_path):
    L, em, tr, me = falso; D, P = dados(); i = D.index("2026-08-15")
    cfg = tmp_path / "c.json"; d = tmp_path / "d.jsonl"
    cfg.write_text(json.dumps(dict(sementes=dict(trader=tr.seed, mercado=me.seed), emissor=em.address, capital=2.4, xrp_fora=100.0)))
    assert X.rodar_testnet(cfg, P, D, i, 90, 0, d) == 0
    R = X.laudo_testnet(d, 2.4)
    assert R["aprovado"], R


def test_rede_errada_e_teto(falso):
    L, em, tr, _ = falso; L.rede = 0
    with pytest.raises(RuntimeError): X.conferir_rede(L, X.TESTNET)
    with pytest.raises(RuntimeError): X.PoolXRPL(L, tr, IssuedCurrency(currency="USD", issuer=em.address), lambda: (1.0, 0), 1.0, 100).estado()


# ---------- portão da mainnet ----------
def test_mainnet_so_abre_com_tudo_certo(tmp_path):
    env = dict(MESA_MAINNET=travas.FRASE, MESA_SEMENTE="x", MESA_TETO_USD="20")
    assert len(travas.pendencias({}, tmp_path)) == 5
    for n in ("laudo_backtest", "laudo_testnet"):
        (tmp_path / f"{n}.json").write_text(json.dumps(dict(aprovado=True, codigo=travas.impressao(), criterios={})))
    assert travas.pendencias(env, tmp_path) == []
    assert travas.pendencias({**env, "MESA_TETO_USD": "5000"}, tmp_path) and travas.pendencias({**env, "MESA_TETO_USD": "nan"}, tmp_path)
    (tmp_path / "laudo_backtest.json").write_text(json.dumps(dict(aprovado=True, codigo="velho", criterios={})))
    assert travas.pendencias(env, tmp_path)

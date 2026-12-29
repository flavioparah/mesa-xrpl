"""Mesa 2: regras novas, plantão e isolamento da Mesa 1."""
import json
import re
from decimal import Decimal

import pytest

from mesa import noite as N, noite_dois as D, noite_rede as R
from test_noite_rede import Ledger

H = N.VELA; A = "AAA.rA_XRP"; B = "BBB.rB_XRP"


def moeda(preco=1.0, base=1.0, sobe=0.0, vol=9000.0, liq=3e6, v=1000.0, nome="AAA", balanco=.0):
    c = [base * (1 + balanco * ((i // 6) % 2)) for i in range(51)] + [preco]
    return dict(c=c, v=[v] * 51 + [vol], liq=liq, idade=400, taxa=.003, nome=nome)


@pytest.fixture
def mundo(tmp_path, monkeypatch):
    import asyncio
    real = asyncio.sleep; monkeypatch.setattr("asyncio.sleep", lambda s, *a: real(0))
    class Mu: hora = [1_798_056_060.0]; precos = {}; casa = tmp_path
    monkeypatch.setattr(D.time, "time", lambda: Mu.hora[0]); monkeypatch.setattr(D.time, "sleep", lambda s: None)
    monkeypatch.setattr(N, "risco_emissor", lambda e: "")
    monkeypatch.setattr(R, "generate_faucet_wallet", lambda c, wallet: c.contas.setdefault(wallet.address, dict(xrp=Decimal(0), seq=5)).__setitem__("xrp", c.contas[wallet.address]["xrp"] + 200))
    def baixar(u):
        ks = u.split("/multi/")[1].split(","); Mu.pedidos = getattr(Mu, "pedidos", 0) + 1
        v = Mu.precos.pop(0) if isinstance(Mu.precos, list) else Mu.precos
        return dict(data=[dict(attributes=dict(address=k, base_token_price_usd=str(v.get(k, 1)), quote_token_price_usd="0.8", reserve_in_usd="3000000")) for k in ks])
    monkeypatch.setattr(N, "baixar", baixar)
    def leitura(**m):
        Mu.hora[0] += H; M = {"XRP": dict(moeda(nome="XRP"), risco="")} | {k: dict(x, risco=lambda: "") for k, x in m.items()}
        N.deixar_leitura(tmp_path, M, int(Mu.hora[0]))
        with (tmp_path / "noite_diario.jsonl").open("a") as f: f.write(json.dumps(dict(t=int(Mu.hora[0]), patrimonio=950.0)) + "\n")
    Mu.leitura = staticmethod(leitura); return Mu


def test_regras_novas():
    m = D.MesaDois(); normal, disparada = moeda(1.03), moeda(1.3)
    assert N.Noite.faro(m, normal) and m.faro(normal) and N.Noite.faro(m, disparada) and not m.faro(disparada)
    agitada = moeda(1.3, balanco=.2); assert not m.esticada(agitada) or m.ritmo(agitada)[1] < .15
    r = m.volta(1, {A: disparada, B: dict(moeda(1.03, nome="BBB"), v=[0.0] * 51 + [9000.0])})
    assert r["eventos"][0]["t"] == A and r["eventos"][0]["ok"] is False and B not in m.vistas and not m.pos
    base = N.Regras(); assert all(getattr(m.regras, k) == getattr(base, k) for k in base.__dict__)      # o resto é igual


def test_plantao_confirma_antes_de_vender(mundo):
    d = D.Dupla(mundo.casa); d.painel(); assert "se arrumando" in (mundo.casa / "noite/mesa2.html").read_text() and not d.passo()
    mundo.leitura(**{A: moeda(1.03)}); assert d.passo() and A in d.m.pos and not d.passo()
    e = d.m.pos[A]["entrada"]; mundo.hora[0] += 300; assert not d.passo() and not hasattr(mundo, "pedidos")        # ainda não deu 10 minutos
    mundo.hora[0] += 300; mundo.precos = [{A: e * .7}, {A: e}]; d.passo(); assert A in d.m.pos                     # leitura maluca, não confirmada
    mundo.hora[0] += 600; mundo.precos = {A: e * .84}; assert d.passo() and not d.m.pos and d.m.fechados[0]["ganho"] > -17
    L = D.linhas(d.diario); assert L[-1]["tipo"] == "plantao" and L[-1]["patrimonio"] == pytest.approx(d.m.caixa)
    X = json.loads(re.search(r"const X=(\{.*?\}),\$=", (mundo.casa / "noite/mesa2.html").read_text()).group(1)); assert X["passos"][-1]["vg"] == 1 and len(X["ts"]) == len(X["tokens"]["AAA"]["c"])
    P = json.loads((mundo.casa / "noite/placar.json").read_text()); assert P["m1"][0] == P["xrp"][0] == 1000 and len(P["m2"]) == 2
    mundo.leitura(**{A: moeda(1.0)}); f = D.Dupla(mundo.casa); assert f.m.caixa == d.m.caixa and f.passo() and not f.passo()   # reinício não decide duas vezes


def test_leitura_velha_ou_quebrada_nao_decide(mundo):
    d = D.Dupla(mundo.casa); mundo.leitura(**{A: moeda(1.03)}); mundo.hora[0] += 4000; assert not d.passo() and not d.diario.exists()
    (mundo.casa / "noite_leitura.json").write_text("{quebr"); assert not d.passo()
    N.deixar_leitura(mundo.casa / "nao_existe", {}, 1)                       # falha aqui nunca sobe para a Mesa 1


def test_moeda_que_saiu_da_lista_continua_vigiada(mundo, monkeypatch):
    d = D.Dupla(mundo.casa); mundo.leitura(**{A: moeda(1.03)}); d.passo()
    monkeypatch.setattr(N, "olhar", lambda *a, **k: (_ for _ in ()).throw(OSError("429"))); mundo.leitura(); assert d.passo() and A in d.m.pos
    assert A in D.linhas(d.diario)[-1]["precos"]; mundo.hora[0] += 600; mundo.precos = {A: .5}; d.passo(); assert not d.m.pos


def test_mesa2_na_testnet_com_carteira_propria(mundo):
    L = Ledger()
    casa = mundo.casa / "mesa2"; casa.mkdir(); d = D.Dupla(mundo.casa, R.Rede(casa, lambda: L)); mundo.leitura(**{A: moeda(1.03)}); d.passo(); assert d.em_dia
    mundo.hora[0] += 600; mundo.precos = {A: .5}; d.passo(); assert d.em_dia
    X = json.loads(re.search(r"const X=(\{.*?\}),\$=", (mundo.casa / "noite/mesa2.html").read_text()).group(1)); p = X["passos"][-1]
    assert len(p["tx"]) == 64 and len(p["od"][0][4]) == 64 and X["rede"]["conf"]["ok"] and (casa / "noite_testnet.json").exists()
    assert not any(s in f.read_text() for s in d.rede.e["sementes"].values() for f in (mundo.casa / "noite").iterdir())

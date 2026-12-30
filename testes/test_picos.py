"""Mesa 3: ordens no livro, corte, limites do dia, reinício e registro na testnet."""
import json
import re

import pytest

from mesa import noite as N, picos as P
from mesa.noite_rede import Rede
from test_noite_dois import mundo  # noqa: F401
from test_noite_rede import Ledger

B = 1_798_056_000
V = lambda n, ab, al=None, ba=None, fe=None, vol=50_000.0: [B + n * 900, ab, max(ab, fe or ab) if al is None else al, min(ab, fe or ab) if ba is None else ba, fe or ab, vol]
calma = lambda n=100, p=1.0: [V(k, p) for k in range(n)]


def test_compra_no_livro_sem_taxa_e_vende_no_alvo():
    m = P.MesaPicos(); L = calma(); assert not m.passo(L) and m.ordem["preco"] == pytest.approx(.993) and m.ordem["usd"] == 300
    L.append(V(100, 1, ba=.9925)); assert not m.passo(L) and not m.pos                                   # encostou, mas não passou da ordem
    L.append(V(101, 1, ba=.98, vol=100)); assert not m.passo(L)                                          # passou sem volume
    p = m.ordem["preco"]; L.append(V(102, 1, ba=p * .998, fe=.995)); o, = m.passo(L); assert o["preco"] == p and m.caixa == pytest.approx(700, abs=1e-4)
    a = m.pos["XRP"]["alvo"]; L.append(V(103, .995, al=a * 1.0005)); assert not m.passo(L)
    L.append(V(104, .995, al=a * 1.002)); o, = m.passo(L); assert o["ganho"] == pytest.approx(3, abs=1e-3) and m.economia == pytest.approx((300 + 303) * m.taxa)


def test_corte_paga_taxa_e_pior_caso_na_mesma_vela():
    m = P.MesaPicos(); L = calma(); m.passo(L); L.append(V(100, 1, al=1.05, ba=.95, fe=1)); c, v = m.passo(L)     # caiu e subiu na mesma vela: vale o corte
    assert c["lado"] == "compra" and v["motivo"] == "corte" and v["ganho"] == pytest.approx(300 * (.985 * (1 - m.taxa) - 1), abs=.1)
    m = P.MesaPicos(); L = calma(); m.passo(L); L.append(V(100, 1, ba=.99, fe=.991)); m.passo(L); L.append(V(101, .95)); v, = m.passo(L); assert v["preco"] == .95   # abriu abaixo do corte
    m = P.MesaPicos(); L = calma(); m.passo(L); L.append(V(100, 1, ba=.99, fe=.992)); m.passo(L)
    for k in range(101, 160):
        L.append(V(k, .992)); o = m.passo(L)
        if o: break
    assert o[0]["motivo"] == "prazo" and k == 148


def test_barreiras():
    def ordem(L, **k):
        m = P.MesaPicos(); m.passo(L[:-1]); [setattr(m, a, b) for a, b in k.items()]; m.passo(L); return m.ordem, [e["a"] for e in m.eventos if e["ok"] is False]
    assert ordem(calma())[0]
    assert ordem([V(k, 1.0 if k < 50 else .94) for k in range(100)]) == (None, ["Perito"])
    assert ordem(calma(96) + [V(k, 1, vol=10) for k in range(96, 101)]) == (None, ["Fluxo"])
    m = P.MesaPicos(); L = calma(); m.passo(L); m.dia[2] = 2; m.armar(L); assert not m.ordem; m.dia[1:] = [4, 0]; m.armar(L); assert not m.ordem
    m = P.MesaPicos(); m.passo(calma()); assert not m.passo(calma(104) + [V(104, 1, ba=.9, fe=1), V(105, 1)]) and not m.pos      # ficou fora do ar: ordem velha não vale


def test_processo_reinicio_painel_e_testnet(mundo, monkeypatch):
    from test_noite_dois import moeda, A
    from mesa.noite_dois import Dupla
    dois = Dupla(mundo.casa); mundo.leitura(**{A: moeda(1.0)}); dois.passo()
    L = Ledger(); C = calma(140); casa = mundo.casa / "mesa3"; casa.mkdir(); red = lambda: Rede(casa, lambda: L)
    monkeypatch.setattr(N, "baixar", lambda u: dict(data=dict(attributes=dict(ohlcv_list=list(reversed(C))))))
    monkeypatch.setattr(P.time, "time", lambda: C[-1][0] + 900 + 70); d = P.Picos(mundo.casa, red()); d.painel(); assert "Mesa 3" in (mundo.casa / "noite/mesa3.html").read_text()
    assert d.passo() and d.em_dia and not d.passo(); C.append(V(140, 1, ba=.985, fe=.99)); d = P.Picos(mundo.casa, red()); assert d.passo() and d.m.pos and d.em_dia
    e = P.Picos(mundo.casa, red()); assert e.m.pos == d.m.pos and not e.passo(); C.append(V(141, 1.01, al=1.02)); assert e.passo() and not e.m.pos and e.em_dia
    X = json.loads(re.search(r"const X=(\{.*?\}),\$=", (mundo.casa / "noite/mesa3.html").read_text()).group(1)); assert X["mesa"] == 3 and len(X["fim"]) == 1 and X["rede"]["conf"]["ok"]
    assert len(X["ts"]) == len(X["tokens"]["XRP"]["c"]) == X["ini"] + len(X["passos"]) and all(len(o[4]) == 64 for p in X["passos"] for o in p["od"])
    S = json.loads((mundo.casa / "noite/placar.json").read_text()); assert len(S["m3"]) == len(S["ts"]) == len(S["m1"]) and S["m3"][-1] > 1000 and S["m3"][0] == S["m2"][0] == 1000


def test_vela_faltando(monkeypatch):
    C = [V(k, 1 + k / 1e4) for k in range(150) if k != 120]; monkeypatch.setattr(N, "baixar", lambda u: dict(data=dict(attributes=dict(ohlcv_list=C))))
    fim = B + 150 * 900; assert len(P.velas(fim + 60)) == 150 and P.velas(fim + 60)[120][5] == 0
    assert len(P.velas(fim + 900 + 100)) == 150 and len(P.velas(fim + 900 + 700)) == 151      # atraso da fonte: espera; depois assume sem negócio

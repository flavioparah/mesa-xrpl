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
    L.append(V(100, 1, ba=.9905)); assert not m.passo(L) and not m.pos                                   # encostou, mas não passou da ordem
    L.append(V(101, 1, ba=.98, vol=100)); assert not m.passo(L)                                          # passou sem volume
    p = m.ordem["preco"]; L.append(V(102, 1, ba=p * .996, fe=.995)); o, = m.passo(L); assert o["preco"] == p and m.caixa == pytest.approx(700, abs=1e-4)
    a = m.pos["XRP"]["alvo"]; L.append(V(103, .995, al=a * 1.002)); assert not m.passo(L)
    L.append(V(104, .995, al=a * 1.004)); o, = m.passo(L); assert o["ganho"] == pytest.approx(3, abs=1e-3) and m.economia == pytest.approx((300 + 303) * m.taxa)


def test_corte_paga_taxa_e_pior_caso_na_mesma_vela():
    m = P.MesaPicos(); L = calma(); m.passo(L); L.append(V(100, 1, al=1.05, ba=.95, fe=1)); c, v = m.passo(L)     # caiu e subiu na mesma vela: vale o corte
    assert c["lado"] == "compra" and v["motivo"] == "corte" and v["ganho"] == pytest.approx(300 * (.985 * (1 - m.taxa) - 1), abs=.1)
    m = P.MesaPicos(); L = calma(); m.passo(L); L.append(V(100, 1, ba=.989, fe=.991)); m.passo(L); L.append(V(101, .97, fe=.96)); v, = m.passo(L); assert v["preco"] == .96   # o programa só vê o fechamento
    m = P.MesaPicos(); L = calma(); m.passo(L); L.append(V(100, 1, ba=.989, fe=.992)); m.passo(L)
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


def test_mesa_encerra_e_julga():
    m = P.MesaPicos(); L = calma(); m.caixa = 849; m.passo(L); m.armar(L); assert not m.ordem and P.julgar(m, 1000)["estado"] == "reprovada"
    g = lambda x, n: [dict(ganho=x, t=0, motivo="alvo")] * n
    m = P.MesaPicos(); m.passo(L); m.fechados = g(3, 99); m.caixa = 1297; assert P.julgar(m, 1000)["estado"] == "em teste"; m.armar(L); assert m.ordem
    m.fechados = g(3, 100); m.armar(L); assert not m.ordem and P.julgar(m, 1000)["estado"] == "aprovada" and P.julgar(m, 1300)["estado"] == "reprovada"
    m.fechados = g(3, 62) + g(-5, 38); assert P.julgar(m, 1000)["faixa"][0] < 0 and P.julgar(m, 1000)["estado"] == "reprovada"


def test_caixa_fecha_e_economia_fica_fora_do_lucro():
    import random
    r = random.Random(3); p = 1.0; m = P.MesaPicos(); L = []
    for k in range(3000):
        a = p; q = [p := p * (1 + r.gauss(0, .001)) for _ in range(6)]; L.append(V(k, a, max(a, *q), min(a, *q), p))
        if k >= 97: m.passo(L[-98:])
    aberto = sum(x["custo"] for x in m.pos.values()); assert len(m.fechados) > 5 and m.economia > 0
    assert m.caixa + aberto == pytest.approx(1000 + sum(f["ganho"] for f in m.fechados), abs=.01)


def test_queda_entre_estado_e_diario_nao_perde_nem_repete(tmp_path, monkeypatch):
    C = calma(140); monkeypatch.setattr(N, "baixar", lambda u: dict(data=dict(attributes=dict(ohlcv_list=C)))); monkeypatch.setattr(P.time, "time", lambda: C[-1][0] + 970)
    d = P.Picos(tmp_path); d.passo(); C.append(V(140, 1, ba=.985, fe=.99)); monkeypatch.setattr(P.Picos, "escrever", lambda s, r: (_ for _ in ()).throw(OSError("disco")))
    with pytest.raises(OSError): d.passo()
    monkeypatch.undo(); monkeypatch.setattr(P.time, "time", lambda: C[-1][0] + 970); monkeypatch.setattr(N, "baixar", lambda u: dict(data=dict(attributes=dict(ohlcv_list=C))))
    e = P.Picos(tmp_path); L = P.linhas(e.diario); assert len(L) == 2 and len(L[-1]["ordens"]) == 1 and e.m.pos and not e.passo()


def test_versao_nova_arquiva_o_ensaio(tmp_path):
    (tmp_path / "noite_estado.json").write_text('{"caixa": 1}'); (tmp_path / "noite_testnet.json").write_text("{}"); (tmp_path / "livro.jsonl").write_text("")
    assert P.arquivar(tmp_path) and not (tmp_path / "noite_estado.json").exists() and (tmp_path / "livro.jsonl").exists() and len(list(tmp_path.glob("ensaio_*/noite_*"))) == 2
    d = P.Picos(tmp_path.parent / "x"); d.guardar(); assert not P.arquivar(d.eu)


def test_livro_de_ofertas(monkeypatch):
    from mesa import lp
    def ofertas(m, esperas=0, taker_gets=None, **k):
        rl = lambda v: dict(currency="RLUSD", issuer="r", value=str(v))
        if taker_gets["currency"] == "XRP": return dict(offers=[dict(TakerGets="100000000", TakerPays=rl(76)), dict(TakerGets="100000000", TakerPays=rl(75), taker_gets_funded="0"), dict(TakerGets="50000000", TakerPays=rl(37.55))])
        return dict(offers=[dict(TakerGets=rl(74.9), TakerPays="100000000"), dict(TakerGets=rl(70), TakerPays="100000000")])
    monkeypatch.setattr(lp, "perguntar", ofertas); f = P.livro(); assert f["ask"] == pytest.approx(.751) and f["bid"] == pytest.approx(.749) and f["usd_ask"] == 38 and f["usd_bid"] == 75


def test_dose_e_a_comparacao_justa():
    from mesa.placar import dose
    L = [dict(t=t, patrimonio=1000, pos=dict(X=dict(vale=v)), precos=dict(XRP=p)) for t, v, p in ((0, 300, 1.0), (10, 0, 1.1), (30, 0, .9))]
    assert dose(L) == pytest.approx(1000 * (1 - .1 * .1)) and dose(L[:1]) == 1000


def test_exame_do_passado(tmp_path, monkeypatch):
    import random
    from mesa import picos_passado as X
    r = random.Random(1); p = .8; C = []
    for k in range(6000):
        a = p; q = [p := p * (1 + r.gauss(0, .0009)) for _ in range(6)]; C.append(V(k, a, max(a, *q), min(a, *q), p))
    monkeypatch.setattr(X.time, "time", lambda: C[-1][0] + 960); monkeypatch.setattr(X.time, "sleep", lambda s: None)
    def baixar(u): fim = int(u.split("before_timestamp=")[1]); return dict(data=dict(attributes=dict(ohlcv_list=[c for c in C if c[0] < fim][-1000:])))
    monkeypatch.setattr(N, "baixar", baixar); H = X.baixar(tmp_path, 50); assert len(H) >= 4800 and H[-1] == C[-1]
    L = X.laudo(H, sorteios=60); assert L["apostas"] > 10 and L["apostas"] == sum(L["saidas"].values()) and not L["aprovado"] and len(L["criterios"]) == 6     # sem vantagem no preço, tem que reprovar


def test_livro_real_atende_a_ordem(tmp_path, monkeypatch):
    C = calma(140); hora = [C[-1][0] + 970]; monkeypatch.setattr(N, "baixar", lambda u: dict(data=dict(attributes=dict(ohlcv_list=C)))); monkeypatch.setattr(P.time, "time", lambda: hora[0])
    foto = dict(bid=.99, ask=1.0, usd_bid=9e3, usd_ask=9e3); monkeypatch.setattr(P, "livro", lambda: dict(foto, t=int(hora[0]))); d = P.Picos(tmp_path); d.passo(); o = d.m.ordem["preco"]
    hora[0] += 300; foto["ask"] = o * 1.0001; d.fotografar(); assert not d.cruzou(C[-1][0] + 900)[0]
    foto.update(ask=o * .9999, usd_ask=10); d.fotografar(); assert not d.cruzou(C[-1][0] + 900)[0]                # cruzou, mas sem tamanho
    foto["usd_ask"] = 9e3; d.fotografar(); assert d.cruzou(C[-1][0] + 900) == (True, False) and not d.cruzou(C[-1][0])[0]
    C.append(V(140, 1, ba=.9935, fe=.994)); hora[0] = C[-1][0] + 970; d.passo(); assert d.m.pos and d.m.feitos[0]["preco"] == o
    assert P.Picos(tmp_path).nfotos == 3

import json
import random
import time

import pytest

from mesa import dois_passado as X, noite as N
from mesa.noite import VELA, XRP

T0 = 1_780_000_000 // VELA * VELA


def historico(n=700, moedas=9, impulso=0.0, semente=3):
    """impulso: depois de um salto com volume, a moeda continua andando na mesma direção."""
    r = random.Random(semente); M = {}
    for k in range(moedas):
        p, L, forca, lado = 1.0, [], 0, 1
        for i in range(n):
            salto = k and r.random() < .02; a = p
            if salto: lado = r.choice((1, -1)); p *= 1 + .12 * lado; forca = 14
            p *= 1 + r.gauss(0, .02) + (impulso * lado if forca else 0); forca = max(0, forca - 1)
            L.append([T0 + i * VELA, max(a, p) * 1.002, min(a, p) * .998, p, 9000.0 if salto else 2000.0])
        nome = XRP if not k else f"M{k}"; M[XRP if not k else f"{nome}.r{k}_XRP"] = dict(nome=nome, liq=3e5, nasceu=T0 - 90 * 86400, taxa=.003, risco="", L=L)
    return dict(versao=1, ate=T0 + n * VELA, M=M)


def test_sem_vantagem_reprova_e_com_impulso_plantado_lucra():
    nada = X.laudo(historico(), sorteios=20); assert 850 < nada["final"] < 1150 and not nada["aprovado"] and len(nada["criterios"]) == 8
    boa = X.laudo(historico(n=950, moedas=12, impulso=.03), sorteios=20); assert boa["final"] > 1300 and boa["ganhas"] == boa["apostas"] > 5 and boa["faixa"][0] > 0, boa


def test_nao_ve_o_futuro():
    H = historico(); t0, n, S = X.alinhar(H); m, c, _ = X.rodar(S, t0, n); corte = 400; r = random.Random(1)
    for k in S:
        for s in "chbv":
            for i in range(corte, n - 1): S[k][s][i] *= r.uniform(.5, 2)      # a última vela só serve de régua para a liquidez
    c2 = X.rodar(S, t0, n)[1]; ate = corte - X.HIST - 1; assert c[:ate] == c2[:ate] and c != c2


def test_freio_rigido_vende_no_limite_ou_pior():
    H = historico(60, 2); t0, n, S = X.alinhar(H); k = "M1.r1_XRP"; q = S[k]
    for baixa, fecha, sai in ((.84, .95, .85), (.80, .82, .82), (.86, .9, None)):
        m = X.MesaDois(); m.comprar(0, k, dict(c=[1.0], liq=3e5, taxa=.003), 100.0); q["b"][50], q["c"][50], q["h"][50] = baixa, fecha, 1.0; X.vigiar(m, S, 50, 1, 1.0)
        assert (m.feitos[-1]["preco"] == pytest.approx(sai)) if sai else k in m.pos


def test_lista_so_tem_doze_moedas_e_nenhuma_antes_de_nascer():
    H = historico(200, 20); k = "M5.r5_XRP"; H["M"][k]["L"] = H["M"][k]["L"][150:]; t0, n, S = X.alinhar(H)
    assert len(X.olhada(S, t0, 100)) == 13 and k not in X.olhada(S, t0, 100, ()) and S[k]["ini"] == 150


def test_baixa_uma_vez_por_moeda_e_retoma(tmp_path, monkeypatch):
    H = historico(80, 3); pedidos = []; monkeypatch.setattr(X.time, "sleep", lambda s: None); monkeypatch.setattr(N, "taxa_amm", lambda *a: .004); monkeypatch.setattr(N, "risco_emissor", lambda e: "")
    monkeypatch.setattr(X.time, "time", lambda: H["ate"] + 60.0); cai = [True]
    def atr(a): return dict(attributes=dict(address=a, reserve_in_usd="100000", pool_created_at="2025-01-01T00:00:00Z"))
    def baixar(u, esperas=None):
        pedidos.append(u)
        if "/ohlcv/" not in u: return dict(data=[atr(N.POOL_XRP), atr("M1.r1_XRP"), atr("M2.r2_XRP"), atr("RLUSD.rX_XRP")])
        if "M2" in u and cai[0]: raise KeyError("queda")
        k = next((k for k in H["M"] if k != XRP and k in u), XRP); return dict(data=dict(attributes=dict(ohlcv_list=[[x[0], x[3], *x[1:]] for x in H["M"][k]["L"]])))
    monkeypatch.setattr(N, "baixar", baixar)
    with pytest.raises(KeyError): X.baixar(tmp_path)
    cai[0] = False; antes = len(pedidos); R = X.baixar(tmp_path); assert len(pedidos) - antes == 1 and set(R["M"]) == set(H["M"]) and R["M"]["M1.r1_XRP"]["L"] == H["M"]["M1.r1_XRP"]["L"]
    casa = tmp_path / "saida"; (casa / "mesa2").mkdir(parents=True); (tmp_path / "historico_4h.json").rename(casa / "mesa2/historico_4h.json"); (casa / "mesa2/noite_diario.jsonl").write_text(json.dumps(dict(precos={XRP: 1})))
    X.principal(casa); dois, um = (json.loads((casa / a).read_text()) for a in ("mesa2/laudo.json", "laudo_passado.json")); assert dois["moedas"] == um["moedas"] == 3 and not um["aprovado"] and um["otimista"] is None and dois["mesa1"]["final"] == um["final"]
    assert not X.faltam(casa) and len(pedidos) == antes + 1


def test_as_duas_mesas_fazem_a_mesma_prova_com_as_regras_de_cada_uma():
    H = historico(); um, dois = X.laudo(H, 20, classe=N.Noite), X.laudo(H, 20); assert [c[0] for c in um["criterios"]] == [c[0] for c in dois["criterios"]] and um["final"] == dois["mesa1"]["final"] != dois["final"]
    assert abs(1000 + um["aberto"] + (um["media"] or 0) * um["apostas"] - um["final"]) < .01 * um["apostas"] + .02
    from mesa.pronta import nota
    assert "de 8" in nota(um) and nota(dict(criterios={}, aprovado=False)) == "Reprovada"

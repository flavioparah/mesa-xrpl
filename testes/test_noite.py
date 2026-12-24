import json
import re
from pathlib import Path

import pytest

from mesa import lp, noite as N, travas


def token(c, v=None, **k):
    return {**dict(c=list(c), v=list(v or [1000.0] * (len(c) - 1) + [5000.0]), liq=200_000.0, idade=400, taxa=0.003), **k}


SOBE = [1 + i * .001 for i in range(50)]


def entra(m=None, **k):
    m = m or N.Noite(); r = m.volta(0, {"A": token(SOBE, **k)}); return m, r


def test_entra_com_no_maximo_10_por_cento():
    m, r = entra()
    assert m.feitos[0]["usd"] == pytest.approx(100) and [e["a"] for e in r["eventos"]] == ["Faro", "Fluxo", "Perito", "Balança", "Gatilho", "Escriba"]
    assert 990 < r["patrimonio"] < 1000            # taxa e impacto custam na hora


@pytest.mark.parametrize("k", [dict(v=[1000.0] * 50), dict(liq=10_000.0), dict(idade=3), dict(risco="emissor pode criar"), dict(risco=lambda: "x")])
def test_vetos(k):
    m, r = entra(**k); assert not m.feitos and any(e["ok"] is False for e in r["eventos"])


def test_ordem_encolhe_em_pool_raso():
    m, _ = entra(N.Noite(caixa=100_000.0), liq=30_000.0)
    assert m.feitos[0]["usd"] == pytest.approx(15_000 * .015 / .985)


def test_freio_e_colheita():
    m, _ = entra(); m.volta(1, {"A": token(SOBE + [SOBE[-1] * .84])})
    assert not m.pos and m.fechados[0]["ganho"] < -15
    m, _ = entra(); m.volta(1, {"A": token(SOBE + [2.0])}); assert m.pos["A"]["colhido"] and m.feitos[-1]["motivo"] == "colheita"
    m.volta(2, {"A": token(SOBE + [2.0, 1.55])}); assert not m.pos and m.fechados[0]["ganho"] > 0


def test_dinheiro_fecha():
    V = N.velas(); m, D = N.rodar(V)
    assert m.caixa == pytest.approx(1000 + sum(f["usd"] * (1 if f["lado"] == "venda" else -1) for f in m.feitos))
    ganho = sum(f["ganho"] for f in m.feitos if f["ganho"] is not None)
    assert m.caixa + sum(p["custo"] for p in m.pos.values()) == pytest.approx(1000 + ganho) and min(d["caixa"] for d in D) >= 0


def test_nao_ve_o_futuro():
    V = N.velas(); corte = 100; W = {k: L[:corte] + [(t, p * 3, v * 9) for t, p, v in L[corte:]] for k, L in V.items()}
    a, b = N.rodar(V)[1], N.rodar(W)[1]; n = corte - N.HIST
    assert a[:n] == b[:n] and a[n:] != b[n:]


def test_emissor(monkeypatch):
    def com(**a): monkeypatch.setattr(lp, "perguntar", lambda m, **p: dict(account_data=a)); return N.risco_emissor("r")
    assert com(Flags=0x00100000) == "" and "criar" in com(Flags=0) and "volta" in com(Flags=0x80100000) and "criar" in com(Flags=0x00100000, RegularKey="rOutra")
    assert "transfer" in com(Flags=0x00100000, TransferRate=1_050_000_000)
    def cai(*a, **k): raise RuntimeError("fora")
    monkeypatch.setattr(lp, "perguntar", cai); assert N.risco_emissor("r") and N.taxa_amm("A", "r") is None


def test_ao_vivo_com_rede_falsa(monkeypatch, tmp_path):
    agora = 1_798_066_800.0; fim = int(agora // N.VELA) * N.VELA; cod = "4E4F525448".ljust(40, "0"); a = f"{cod}.rEmissor_XRP"
    pool = dict(attributes=dict(address=a, base_token_price_usd="1.06", reserve_in_usd="200000", pool_created_at="2025-01-01T00:00:00Z"))
    L = [[fim - N.VELA * (50 - i), 1, 1, 1, 1 + i * .001, 5000 if i == 49 else 1000] for i in range(50) if i != 20] + [[fim, 1, 1, 1, 9.0, 1]]
    monkeypatch.setattr(N, "baixar", lambda u: dict(data=dict(attributes=dict(ohlcv_list=L[::-1]))) if "ohlcv" in u else dict(data=[pool]))
    monkeypatch.setattr(N, "risco_emissor", lambda c: ""); monkeypatch.setattr(N, "taxa_amm", lambda *x: .003)
    monkeypatch.setattr(N.time, "sleep", lambda s: None); monkeypatch.setattr(N.time, "time", lambda: agora)
    M = N.olhar(agora); assert len(M[a]["c"]) == 50 and M[a]["c"][-1] == 1.06 and M[a]["v"][20] == 0 and M[a]["nome"] == "NORTH"
    N.ao_vivo(tmp_path, 1); N.ao_vivo(tmp_path, 1)          # reinício na mesma vela: não decide de novo
    assert len((tmp_path / "noite_diario.jsonl").read_text().splitlines()) == 1
    monkeypatch.setattr(N.time, "time", lambda: agora + N.VELA); N.ao_vivo(tmp_path, 1)
    e = json.loads((tmp_path / "noite_estado.json").read_text())
    assert len(e["feitos"]) == 1 and a in e["pos"] and len((tmp_path / "noite_diario.jsonl").read_text().splitlines()) == 2
    h = (tmp_path / "noite/index.html").read_text(); X = json.loads(re.search(r"const X=(\{.*?\}),\$=", h).group(1)); t = X["tokens"]["NORTH"]
    assert X["ini"] == N.HIST and len(t["c"]) == len(t["v"]) == len(X["ts"]) == N.HIST + 2 and len(X["passos"]) == 2


def test_nao_assina_nem_conta_para_a_mainnet(tmp_path):
    assert not re.search(r"import.*(xrpl|Wallet)|MESA_SEMENTE|submit", Path(N.__file__).read_text())
    (tmp_path / "laudo_noite.json").write_text(json.dumps(dict(aprovado=True, codigo=travas.impressao(), criterios={})))
    assert len(travas.pendencias({}, tmp_path)) == 5


def test_xrp_entra_na_lista_e_ganha_passado(monkeypatch, tmp_path):
    H, urls = N.VELA, []; base = 1_798_056_000 // H * H; hora = [base + 60.0]
    def pool(a, b, q): return dict(attributes=dict(address=a, base_token_price_usd=b, quote_token_price_usd=q, reserve_in_usd="3000000", pool_created_at="2024-08-08T00:00:00Z"))
    outro = "ABC.rEmissor_XRP"
    def baixar(u):
        urls.append(u)
        if "ohlcv" not in u: return dict(data=[pool(N.POOL_XRP, "1.0", "0.77"), pool(outro, "2.0", "0.77")])
        fim = int(hora[0] // H) * H; x = "token=quote" in u
        return dict(data=dict(attributes=dict(ohlcv_list=[[fim - H * i, 1, 1, 1, (.5 if x else 2) + ((fim - H * i - base) // H) * .001, 9000] for i in range(1, 53)])))
    monkeypatch.setattr(N, "baixar", baixar); monkeypatch.setattr(N, "taxa_amm", lambda *a: .003); monkeypatch.setattr(N, "risco_emissor", lambda c: "x")
    monkeypatch.setattr(N.time, "sleep", lambda s: None); monkeypatch.setattr(N.time, "time", lambda: hora[0])
    M = N.olhar(hora[0], ("XRP",)); assert list(M) == ["XRP", outro] and M["XRP"]["c"][-1] == .77 and M["XRP"]["risco"] == "" and M["XRP"]["nome"] == "XRP"
    assert not any("multi" in u for u in urls) and sum("token=quote" in u for u in urls) == 1
    # mesa que já rodava sem o XRP, como a da VPS
    velho = N.olhar
    monkeypatch.setattr(N, "olhar", lambda *a, **k: {x: m for x, m in velho(*a, **k).items() if x != "XRP"}); N.ao_vivo(tmp_path, 1)
    hora[0] += H; N.ao_vivo(tmp_path, 1)
    monkeypatch.setattr(N, "olhar", velho); hora[0] += H; N.ao_vivo(tmp_path, 1)
    X = json.loads(re.search(r"const X=(\{.*?\}),\$=", (tmp_path / "noite/index.html").read_text()).group(1)); c = X["tokens"]["XRP"]["c"]; d = X["tokens"]["ABC"]["c"]
    assert list(X["tokens"])[0] == "XRP" and len(c) == len(d) == N.HIST + 3 and None not in c[-40:] and c[-1] == .77
    # mesmas velas nas mesmas posições: a diferença entre as duas séries é constante no passado
    assert {round(b - a, 6) for a, b in zip(c[5:N.HIST], d[5:N.HIST])} == {1.5} and c[N.HIST] == pytest.approx(c[N.HIST - 1] + 0, abs=.0011)

import json
import random
from mesa import pronta as P
from mesa.placar import placar


def est(g, usd=100.0, perde=.1): return dict(fechados=[dict(ganho=x) for x in g], feitos=[dict(qtd=usd - perde, preco=1.0, usd=usd)] * (2 * len(g)))
def jeito(A): return {i["x"]: i["s"] for i in A["itens"]}
OK = dict(aprovado=True), dict(ok=True)


def test_com_poucas_apostas_nada_de_lucro_conta_como_sim():
    A = P.avaliar("m2", est([83.29]), 1076.39, 1076.39, 996.23, 0, None, dict(ok=True)); s = [i["s"] for i in A["itens"]]
    assert s == ["nao", "cedo", "cedo", "cedo", "cedo", "cedo", "nao", "sim", "nao", "nao"] and A["sim"] == 1 and not A["pronta"]


def test_mesa_boa_passa_no_que_e_resultado_e_ainda_falta_o_botao():
    g = [5.0, 6, 4] * 40; A = P.avaliar("m3", est(g), 1600, 1600, 1000, 580, *OK); s = jeito(A)
    assert [x for x, v in s.items() if v != "sim"] == ["Tem botão de parar tudo"] and not A["pronta"]


def test_sorte_endurece_com_mais_ideias():
    r = random.Random(4); g = [r.gauss(1.1, 5) for _ in range(100)]
    assert P.piso_sorte(g, 1) > P.piso_sorte(g, 9) > P.piso_sorte(g, 50)


def test_custo_conta_compra_venda_e_piso():
    assert abs(P.custos([dict(qtd=99, preco=1, usd=100), dict(qtd=100, preco=1, usd=98), dict(qtd=100, preco=1, usd=100)]) - 3.1) < 1e-9


def test_placar_sai_mesmo_com_estado_estragado_e_sem_vazar_semente(tmp_path):
    (tmp_path / "noite").mkdir(); (tmp_path / "mesa2").mkdir(); L = [dict(t=t, patrimonio=1000.0, pos={}, precos=dict(XRP=1.0)) for t in (1, 2)]
    for p in ("", "mesa2"):
        (tmp_path / p / "noite_diario.jsonl").write_text("\n".join(map(json.dumps, L))); (tmp_path / p / "noite_estado.json").write_text(json.dumps(est([1])))
    (tmp_path / "noite_testnet.json").write_text(json.dumps(dict(sementes=dict(mesa="sEdSEGREDO"), conf=dict(ok=True)))); placar(tmp_path)
    bruto = (tmp_path / "noite/placar.json").read_text(); assert set(json.loads(bruto)["pronta"]) == {"m1", "m2"} and "sEd" not in bruto
    (tmp_path / "noite_estado.json").write_text(json.dumps(dict(fechados=[dict(nada=1)]))); placar(tmp_path)
    X = json.loads((tmp_path / "noite/placar.json").read_text()); assert X["ts"] and "pronta" not in X


def test_ordem_antiga_sem_quantidade_usa_a_taxa_padrao():
    from mesa.noite import Regras
    assert abs(P.custos([dict(t=1, lado="compra", token="X", preco=2.0, usd=100.0, ganho=None, motivo="sinal")]) - 100 * Regras().taxa) < 1e-9

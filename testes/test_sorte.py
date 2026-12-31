import json
from mesa.placar import placar, sorte


def estado(arq, ganhos):
    arq.parent.mkdir(parents=True, exist_ok=True); arq.write_text(json.dumps(dict(fechados=[dict(ganho=g) for g in ganhos]))); return arq


def test_tira_so_as_tres_melhores(tmp_path):
    s = sorte(estado(tmp_path / "e.json", [100, 50, 20, 5, -10])); assert s == dict(n=5, min=30, lucro=165, sem=-5)


def test_perda_nunca_conta_como_melhor(tmp_path):
    assert sorte(estado(tmp_path / "e.json", [10, -3, -4]))["sem"] == -7


def test_sem_arquivo_ou_estragado_nao_derruba_o_placar(tmp_path):
    (tmp_path / "noite").mkdir(); (tmp_path / "noite_estado.json").write_text("{quebrado"); estado(tmp_path / "mesa3/noite_estado.json", [])
    placar(tmp_path); X = json.loads((tmp_path / "noite/placar.json").read_text())
    assert X["sorte"] == {"m3": dict(n=0, min=30, lucro=0, sem=0)}

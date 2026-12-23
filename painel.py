"""Gera saida/painel.html a partir dos laudos e diários do backtest."""
import json
from pathlib import Path
R = Path(__file__).parent
L = json.loads((R / "saida/laudo_backtest.json").read_text())
P = json.loads((R / "saida/laudo_lp.json").read_text())
A = {"parado": 0, "compra": 1, "venda": 2, "vetada": 3}
def linhas(n):
    d = [json.loads(x) for x in (R / f"saida/diario_{n}.jsonl").read_text().splitlines()]
    return [[x["data"], x["preco"], round(x["patrimonio"], 2), round(x["exposicao"], 3), [round(v, 2) for v in x["votos"].values()],
             A.get(x["acao"], 0), round(x.get("usd", 0)), x["risco"], x["aviso"] or "", round(x["alvo"], 2), x["trava"]] for x in d]
D = json.dumps(dict(l=L, p=P, d={n: linhas(n) for n in ("inedito", "validacao")}), ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
(R / "saida/painel.html").write_text((R / "painel_modelo.html").read_text().replace("/*DADOS*/null", D))

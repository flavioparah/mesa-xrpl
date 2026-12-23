"""Portão da mainnet. Todas as condições precisam valer ao mesmo tempo."""
import hashlib
import json
import os
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
FRASE = "ACEITO PERDER TODO O CAPITAL"
TETO_USD = 50.0


def impressao():
    """Assinatura do código que decide. Mudou uma regra, os laudos antigos deixam de valer."""
    h = hashlib.sha256()
    for n in ("agentes", "risco", "mesa", "xrpl_praca"):
        h.update((RAIZ / f"mesa/{n}.py").read_bytes())
    return h.hexdigest()[:16]


def pendencias(env=None, saida=None):
    env, saida = os.environ if env is None else env, saida or RAIZ / "saida"
    falta = []
    for nome, desc in (("laudo_backtest", "backtest"), ("laudo_testnet", "testnet")):
        a = saida / f"{nome}.json"
        if not a.exists():
            falta.append(f"falta o laudo de {desc}"); continue
        L = json.loads(a.read_text())
        if L.get("codigo") != impressao():
            falta.append(f"o laudo de {desc} é de outra versão do código")
        if not L.get("aprovado"):
            ruins = [c["texto"] for c in L["criterios"].values() if not c["passou"]]
            falta.append(f"laudo de {desc} reprovado: " + "; ".join(ruins))
    if env.get("MESA_MAINNET") != FRASE:
        falta.append(f'variável MESA_MAINNET diferente de "{FRASE}"')
    if not env.get("MESA_SEMENTE"):
        falta.append("variável MESA_SEMENTE vazia (use uma carteira só para isto)")
    try:
        if not 0 < float(env.get("MESA_TETO_USD", "0")) <= TETO_USD:
            falta.append(f"MESA_TETO_USD precisa ficar entre 0 e {TETO_USD:.0f}")
    except ValueError:
        falta.append("MESA_TETO_USD não é um número")
    return falta

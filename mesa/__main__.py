import argparse
import json
import os
import sys
import time
from pathlib import Path

from . import travas
from .validacao import RAIZ, dados, laudo

SAIDA = RAIZ / "saida"
CART = SAIDA / "carteiras_testnet.json"

def gravar(nome, R):
    SAIDA.mkdir(exist_ok=True)
    R["codigo"] = travas.impressao()
    (SAIDA / nome).write_text(json.dumps(R, ensure_ascii=False, indent=1))
    for c in R["criterios"].values():
        print("  ok   " if c["passou"] else "  FALHA", c["texto"])
    print("APROVADO" if R["aprovado"] else "REPROVADO")

def mainnet():
    falta = travas.pendencias()
    if falta:
        print("Mainnet bloqueada:"); [print("  -", x) for x in falta]; sys.exit(1)
    from xrpl.clients import JsonRpcClient
    from xrpl.wallet import Wallet
    from . import xrpl_praca as X
    from .mesa import Mesa
    from .risco import Risco
    c = JsonRpcClient(X.MAINNET); X.conferir_rede(c, X.MAINNET)

    def referencia():
        _, p = X.kraken_diario(); return p, 0.0
    praca = X.PoolXRPL(c, Wallet.from_seed(os.environ["MESA_SEMENTE"]), X.RLUSD, referencia,
                       float(os.environ["MESA_TETO_USD"]), xrp_fora=3.0)
    m = Mesa(praca, risco=Risco(destrava_sozinho=False))
    P, _ = X.kraken_diario()
    for i in range(len(P) - 120, len(P)):
        m.chefe.decidir(P[i - 119:i])
    guarda = SAIDA / "estado_mainnet.json"                       # pico e travas sobrevivem a reinício
    if guarda.exists():
        for k, v in json.loads(guarda.read_text()).items():
            setattr(m.risco, k, v)
        if m.risco.trava and input("Mesa travada por queda. Digite ZERAR para só vender o que resta: ") != "ZERAR":
            print(f"Mesa travada por queda. Para religar, reveja o diário e apague {guarda}."); sys.exit(1)
    with (SAIDA / "diario_mainnet.jsonl").open("a") as f:
        while True:
            P, _ = X.kraken_diario()
            r = m.volta(time.strftime("%Y-%m-%d"), P[-119:])
            f.write(json.dumps(r, ensure_ascii=False) + "\n"); f.flush(); print(r["data"], r["acao"], r["risco"])
            guarda.write_text(json.dumps({k: getattr(m.risco, k) for k in ("pico", "anterior", "pausa", "trava")}))
            if r["trava"] and r["exposicao"] < 0.02:
                print("Mesa travada e zerada. Reveja o diário antes de religar."); return
            time.sleep(86400 - time.time() % 86400 + 300)       # 00:05 UTC, com o dia fechado

ap = argparse.ArgumentParser(prog="mesa", description="Mesa de agentes para o XRP Ledger")
s = ap.add_subparsers(dest="cmd", required=True)
b = s.add_parser("backtest", help="roda a validação e grava o laudo"); b.add_argument("--sorteios", type=int, default=500)
t = s.add_parser("testnet", help="cria o campo de provas e negocia com dinheiro de teste")
t.add_argument("passo", choices=["conferir", "preparar", "rodar", "laudo"]); t.add_argument("--barras", type=int, default=90)
t.add_argument("--intervalo", type=float, default=2); t.add_argument("--inicio", default="2026-08-15")
l = s.add_parser("lp", help="estudo de provedor de liquidez: só lê, não envia ordem")
l.add_argument("passo", choices=["medir", "laudo"]); l.add_argument("--dias", type=float, default=7)
o = s.add_parser("noite", help="oito agentes em papel: preço real, dinheiro de mentira, sem carteira")
o.add_argument("passo", choices=["replay", "vivo", "dupla", "picos", "passado", "passado2"]); o.add_argument("--voltas", type=int)
s.add_parser("mainnet", help="só liga se todas as travas passarem")
a = ap.parse_args()
if a.cmd == "backtest":
    gravar("laudo_backtest.json", laudo(a.sorteios))
elif a.cmd == "mainnet":
    mainnet()
elif a.cmd == "noite":
    from . import noite
    SAIDA.mkdir(exist_ok=True)
    if a.passo == "passado":
        from . import picos_passado
        picos_passado.principal(SAIDA / "mesa3")
    elif a.passo == "passado2":
        from . import dois_passado
        (SAIDA / "mesa2").mkdir(exist_ok=True); dois_passado.principal(SAIDA / "mesa2")
    elif a.passo in ("vivo", "dupla", "picos"):
        if a.passo == "picos":
            from . import picos
            (SAIDA / "mesa3").mkdir(exist_ok=True); picos.arquivar(SAIDA / "mesa3")
        rede = None; casa = SAIDA / dict(vivo="", dupla="mesa2", picos="mesa3")[a.passo]; casa.mkdir(exist_ok=True)
        if os.environ.get("MESA_TESTNET") == "sim":              # repete as ordens na testnet, com dinheiro de teste
            from .noite_rede import Rede
            rede = Rede(casa)
        if a.passo == "picos":
            from . import picos
            picos.ao_vivo(SAIDA, rede)
        if a.passo == "dupla":
            from . import noite_dois
            noite_dois.ao_vivo(SAIDA, rede)
        noite.ao_vivo(SAIDA, a.voltas, rede)
    else:
        R, D, Do, h = noite.laudo(); gravar("laudo_noite.json", R); noite.painel_replay(SAIDA / "painel_noite.html", R, D, Do, h)
elif a.cmd == "lp":
    from . import lp
    if a.passo == "medir":
        lp.medir(a.dias)
    gravar("laudo_lp.json", lp.laudo())
elif a.passo == "conferir":
    from . import xrpl_praca as X
    print(X.conferir_testnet())
else:
    from . import xrpl_praca as X
    SAIDA.mkdir(exist_ok=True); D, P = dados(); i = D.index(a.inicio); dia = SAIDA / "diario_testnet.jsonl"
    if a.passo == "preparar":
        print(f"Pronto. Capital de teste: {X.preparar_testnet(CART, P[i]):.2f} USD de teste")
    elif a.passo == "rodar":
        X.rodar_testnet(CART, P, D, i, a.barras, a.intervalo, dia)
    if a.passo != "preparar":
        gravar("laudo_testnet.json", X.laudo_testnet(dia, json.loads(CART.read_text())["capital"]))

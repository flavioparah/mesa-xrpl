"""Pronta para dinheiro real? Só informa: não decide ordem, não conhece carteira e não abre a mainnet (isso é mesa/travas.py).

Critérios escritos em 02/01/2027, iguais para as três mesas. Nenhum pode ser afrouxado depois de ver o resultado; se um mudar, a data muda junto."""
import json
import random

from .noite import Regras

IDEIAS = ("Mesa XRPL original", "liquidez na Mesa XRPL", "Mesa 1", "Mesa 2", "Mesa 3", "Órbita", "liquidez no Órbita", "apostar na queda", "compra e venda simultâneas")
MINIMO = dict(m1=30, m2=30, m3=100)
PASTA = dict(m1="", m2="mesa2", m3="mesa3")
PROVA = dict(m1="laudo_passado.json", m2="mesa2/laudo.json", m3="mesa3/laudo.json")
PISO = .001                                      # ordem no livro quase não paga taxa: conta pelo menos 0,1%, pela diferença entre compra e venda
TEM_LIMITE = dict(m1=False, m2=False, m3=True)   # limite de perda total escrito nas regras da mesa
TEM_BOTAO = False                                # botão de parar tudo, que só uma pessoa religa


def dol(v): return f"US$ {abs(v):,.2f}".replace(",", "_").replace(".", ",").replace("_", ".")


def ler(arq):
    try: return json.loads(arq.read_text())
    except (OSError, ValueError): return None


def piso_sorte(g, ideias=len(IDEIAS), n=6000, semente=9):
    """Ganho médio no pior caso de 95%, já dividindo a margem de erro pelo número de ideias testadas (Bonferroni)."""
    r = random.Random(semente); m = sorted(sum(r.choices(g, k=len(g))) / len(g) for _ in range(n)); return m[int(n * .05 / ideias)]


def custos(feitos):
    """Quanto as ordens já custaram, entre taxa e impacto. As primeiras da Mesa 1 não guardaram a quantidade: nelas vale a taxa padrão da mesa."""
    return sum(max(abs(o["qtd"] * o["preco"] - o["usd"]) if "qtd" in o else Regras().taxa * o["usd"], PISO * o["usd"]) for o in feitos)


def nota(p):
    C = p.get("criterios"); ruins = sum(not c[1] for c in C) if isinstance(C, list) else 0
    return ("Passou" if not ruins else f"Falhou em {ruins} de {len(C)}") + f". US$ 1.000 virariam {dol(p['final'])}, com {p['apostas']} apostas" if isinstance(C, list) else "Reprovada"


def avaliar(k, estado, valor, placar, meta, sem, prova, rede):
    g = [float(f["ganho"]) for f in estado.get("fechados", [])]; n, mn = len(g), MINIMO[k]; cedo = n < mn; R = []
    def por(texto, ok, nota="", espera=False): R.append(dict(x=texto, s="cedo" if espera else "sim" if ok else "nao", n=nota))
    por(f"Encerrou pelo menos {mn} apostas", not cedo, f"{n} de {mn}")
    por("Tem mais dinheiro do que no começo", valor > 1000, f"{'Por enquanto, t' if cedo else 'T'}em {dol(valor)}", cedo)
    por("Ganha da meta: o mesmo dinheiro parado em XRP", meta is not None and placar > meta, f"{'Por enquanto, ' if cedo else ''}{dol(placar)} contra {dol(meta)}" if meta is not None else "", cedo)
    por("Continua no lucro sem as 3 melhores apostas", sem > 0, "" if cedo else f"{'Sobram' if sem > 0 else 'Ficaria devendo'} {dol(sem)}", cedo)
    c = custos(estado.get("feitos", [])); v3 = valor - 2 * c
    por("Continua no lucro se os custos triplicarem", v3 > 1000, f"{'Por enquanto, t' if cedo else 'T'}eria {dol(v3)}", cedo)
    por(f"O lucro não se explica pela sorte, contando as {len(IDEIAS)} ideias que já testamos", not cedo and piso_sorte(g) > 0, "", cedo)
    por("Passou na prova com preços do passado", bool(prova and prova.get("aprovado", prova.get("aprovada"))), prova and nota(prova) or "Prova não feita")
    por("A carteira de testes bate com a da mesa", bool(rede and rede.get("ok")), "" if rede else "Ainda sem conferência")
    por("Tem limite de perda total", TEM_LIMITE[k], "Encerra se perder 15%" if TEM_LIMITE[k] else "Ainda não existe nesta mesa")
    por("Tem botão de parar tudo", TEM_BOTAO, "" if TEM_BOTAO else "Ainda não existe")
    return dict(itens=R, sim=sum(r["s"] == "sim" for r in R), total=len(R), pronta=all(r["s"] == "sim" for r in R))


def pronta(saida, X, series):
    """X: o placar já montado. series: diário de cada mesa. Mesa sem dados fica de fora."""
    S = {}
    for k, L in series.items():
        e = ler(saida / PASTA[k] / "noite_estado.json")
        if not e or not L or not X.get(k): continue
        prova = ler(saida / PROVA[k]); rede = (ler(saida / PASTA[k] / "noite_testnet.json") or {}).get("conf")
        S[k] = avaliar(k, e, L[-1]["patrimonio"], X[k][-1], X.get("dose", {}).get(k), X.get("sorte", {}).get(k, {}).get("sem", 0), prova, rede)
    return S

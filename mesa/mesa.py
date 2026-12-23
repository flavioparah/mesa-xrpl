"""Uma volta da mesa. O mesmo código roda no simulador, na testnet e na mainnet."""
from .agentes import Chefe
from .risco import Ordem, Risco


class Mesa:
    def __init__(self, praca, chefe=None, risco=None, diario=None):
        self.praca, self.chefe, self.risco = praca, chefe or Chefe(), risco or Risco()
        self.diario = diario if diario is not None else []

    def volta(self, data, precos, alvo_forcado=None):
        """precos: histórico já fechado, do mais antigo ao mais novo, sem a barra em que vamos executar."""
        p = self.praca
        e = p.estado()
        patrimonio = e["usd"] + e["xrp"] * e["preco"]
        aviso = self.risco.nova_barra(patrimonio)
        alvo, votos, pesos = self.chefe.decidir(precos)
        if alvo_forcado is not None:
            alvo = alvo_forcado
        if self.risco.trava:
            alvo = 0.0
        atual = e["xrp"] * e["preco"] / patrimonio
        reg = dict(data=data, preco=e["preco"], patrimonio=patrimonio, exposicao=atual, alvo=alvo,
                   votos=votos, pesos=pesos, aviso=aviso, trava=self.risco.trava, acao="parado", risco="")
        falta = alvo - atual
        if abs(falta) >= self.chefe.banda or (self.risco.trava and atual * patrimonio > self.risco.regras.min_ordem_usd):
            pedido = Ordem("compra" if falta > 0 else "venda", abs(falta) * patrimonio)
            ok, nota = self.risco.avaliar(pedido, patrimonio=patrimonio, xrp_usd=e["xrp"] * e["preco"],
                                          caixa_usd=e["usd"], slippage=p.slippage, preco=e["preco"],
                                          referencia=e["referencia"], idade_s=e["idade_s"])
            reg["risco"] = nota
            if ok:
                r = p.executar(ok, self.risco.regras.max_slippage)
                reg.update(acao=ok.lado if r["xrp"] else "não executada", usd=r["usd"], xrp=r["xrp"],
                           custo=r["custo"], tx=r.get("tx", ""))
            else:
                reg["acao"] = "vetada"
        self.diario.append(reg)
        return reg

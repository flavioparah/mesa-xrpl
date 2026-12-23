"""A constituição. O Risco não opina sobre o mercado: só corta, reduz ou veta.
Nenhum outro agente consegue passar por cima dele."""
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Constituicao:
    max_posicao: float = 0.80        # fração máxima do patrimônio em XRP
    max_ordem: float = 0.25          # fração máxima do patrimônio por ordem
    min_ordem_usd: float = 5.0
    max_slippage: float = 0.01
    max_desvio_preco: float = 0.02   # preço do pool x preço de referência
    max_idade_s: float = 120         # dado mais velho que isto não serve
    perda_dia: float = 0.08          # passou disto, não compra por alguns dias
    pausa_compras: int = 3
    max_queda: float = 0.20          # queda desde o pico: zera e trava
    trava_barras: int = 30


@dataclass
class Ordem:
    lado: str                        # "compra" ou "venda" de XRP
    usd: float
    motivo: str = ""


@dataclass
class Risco:
    regras: Constituicao = field(default_factory=Constituicao)
    destrava_sozinho: bool = True    # na mainnet é False: só uma pessoa destrava
    pico: float = 0.0
    anterior: float = 0.0
    pausa: int = 0
    trava: int = 0

    def nova_barra(self, patrimonio):
        """Chamado uma vez por barra, antes de qualquer ordem. Devolve um aviso, se houver."""
        c = self.regras
        if self.trava > 0:
            if self.destrava_sozinho:
                self.trava -= 1
                if self.trava == 0:
                    self.pico = self.anterior = patrimonio
                    return "trava encerrada"
            return None
        self.pausa = max(0, self.pausa - 1)
        self.pico = max(self.pico, patrimonio)
        aviso = None
        if self.anterior and patrimonio < self.anterior * (1 - c.perda_dia):
            self.pausa = c.pausa_compras
            aviso = f"queda de {1 - patrimonio / self.anterior:.1%} em uma barra: compras pausadas"
        if patrimonio < self.pico * (1 - c.max_queda):
            self.trava = c.trava_barras
            aviso = f"queda de {1 - patrimonio / self.pico:.1%} desde o pico: zerar e travar"
        self.anterior = patrimonio
        return aviso

    def avaliar(self, ordem, *, patrimonio, xrp_usd, caixa_usd, slippage, preco, referencia, idade_s=0.0):
        """Devolve (ordem aprovada ou None, explicação)."""
        c = self.regras
        if not all(x == x and x > 0 for x in (patrimonio, preco, referencia)):
            return None, "veto: dado inválido"
        if idade_s > c.max_idade_s:
            return None, "veto: preço velho"
        if abs(preco / referencia - 1) > c.max_desvio_preco:
            return None, "veto: pool longe da referência"
        usd, notas = ordem.usd, []
        if ordem.lado == "compra":
            if self.trava:
                return None, "veto: mesa travada"
            if self.pausa:
                return None, "veto: compras pausadas"
            if usd > (espaco := c.max_posicao * patrimonio - xrp_usd):
                usd = espaco; notas.append("teto de posição")
            if usd > caixa_usd:
                usd = caixa_usd; notas.append("sem alavancagem")
        elif ordem.lado == "venda":
            if usd > xrp_usd:
                usd = xrp_usd; notas.append("sem venda a descoberto")
        else:
            return None, "veto: lado desconhecido"
        if not self.trava and usd > c.max_ordem * patrimonio:    # zerar na trava pode vender tudo
            usd = c.max_ordem * patrimonio; notas.append("teto por ordem")
        if usd < c.min_ordem_usd:
            return None, "veto: ordem pequena demais"
        while self.trava and slippage(ordem.lado, usd) > c.max_slippage and usd / 2 >= c.min_ordem_usd:
            usd /= 2                                       # zerando em pool raso: sai em fatias, uma por barra
            notas = ["saída em fatias"]
        if slippage(ordem.lado, usd) > c.max_slippage:
            return None, "veto: slippage alto"
        return Ordem(ordem.lado, usd, ordem.motivo), "aprovada" + (f" ({', '.join(notas)})" if notas else "")

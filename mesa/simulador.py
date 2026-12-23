"""Praça simulada: um pool AMM de produto constante (x*y=k), como o do XRPL, reequilibrado ao preço de cada dia."""


class PoolSimulado:
    def __init__(self, caixa=1000.0, lado_usd=2_000_000.0, taxa=0.003, taxa_rede_xrp=0.00002):
        self.usd, self.xrp = caixa, 0.0
        self.lado, self.taxa, self.rede = lado_usd, taxa, taxa_rede_xrp
        self.preco = None

    def mercado(self, preco):
        self.preco = preco
        self.py, self.px = self.lado, self.lado / preco

    def estado(self):
        return dict(usd=self.usd, xrp=self.xrp, preco=self.preco, referencia=self.preco, idade_s=0)

    def _troca(self, lado, usd):
        if lado == "compra":
            entra = usd * (1 - self.taxa)
            return self.px * entra / (self.py + entra)          # XRP recebido
        x = usd / self.preco * (1 - self.taxa)
        return self.py * x / (self.px + x)                      # dólar recebido

    def slippage(self, lado, usd):
        r = self._troca(lado, usd)
        return 1 - (r * self.preco if lado == "compra" else r) / usd

    def executar(self, ordem, max_slippage):
        r = self._troca(ordem.lado, ordem.usd)
        if ordem.lado == "compra":
            self.usd -= ordem.usd; self.xrp += r; xrp, custo = r, ordem.usd - r * self.preco
        else:
            xrp = ordem.usd / self.preco; self.xrp -= xrp; self.usd += r; custo = ordem.usd - r
        pago = min(self.rede, self.xrp); self.xrp -= pago
        return dict(xrp=xrp, usd=ordem.usd, custo=custo + self.rede * self.preco)

"""Os agentes da mesa. Regras simples e fixas, sem LLM no caminho da ordem:
toda decisão é reproduzível e pode ser testada contra o histórico."""
import math
import statistics as st


def _retornos(p):
    return [math.log(b / a) for a, b in zip(p, p[1:])]


class Tendencia:
    """Só fica comprado quando o preço está acima das médias, e com menos peso quando a volatilidade sobe."""
    nome, historico = "Tendência", 101

    def alvo(self, p):
        curta, longa = st.fmean(p[-30:]), st.fmean(p[-100:])
        votos = (p[-1] > longa) + (curta > longa)
        vol = st.pstdev(_retornos(p[-31:])) * math.sqrt(365)
        return votos / 2 * min(1.0, 0.60 / max(vol, 1e-9))


class Reversao:
    """Compra quando o preço se afasta para baixo da média de 20 dias e vende quando se afasta para cima."""
    nome, historico = "Reversão", 21

    def alvo(self, p):
        j = [math.log(x) for x in p[-20:]]
        z = (j[-1] - st.fmean(j)) / max(st.pstdev(j), 1e-9)
        return min(1.0, max(0.0, 0.5 - 0.25 * z))


class Rebalanceador:
    """Mantém metade em XRP e metade em dólar. É o agente neutro, sem opinião sobre o preço."""
    nome, historico = "Rebalanceador", 1

    def alvo(self, p):
        return 0.5


class Chefe:
    """Junta os votos. Dá mais peso a quem foi melhor nos últimos 90 dias, sempre com um piso para todos."""
    nome = "Chefe"

    def __init__(self, agentes=None, janela=90, piso=0.15, banda=0.07):
        self.agentes = agentes or [Tendencia(), Reversao(), Rebalanceador()]
        self.janela, self.piso, self.banda = janela, piso, banda
        self.passado = {a.nome: [] for a in self.agentes}
        self.ultimo = {}

    @property
    def historico(self):
        return max(a.historico for a in self.agentes)

    def decidir(self, precos):
        r = precos[-1] / precos[-2] - 1
        for nome, voto in self.ultimo.items():      # resultado de ontem com o voto de ontem
            self.passado[nome] = (self.passado[nome] + [voto * r])[-self.janela:]
        votos = {a.nome: a.alvo(precos) for a in self.agentes}
        self.ultimo = votos
        notas = {}
        for n, h in self.passado.items():
            notas[n] = max(0.0, st.fmean(h) / (st.pstdev(h) + 1e-9)) if len(h) >= 30 else 0.0
        total, livre = sum(notas.values()), 1 - self.piso * len(votos)
        pesos = {n: self.piso + livre * (notas[n] / total if total > 1e-9 else 1 / len(votos)) for n in votos}
        return sum(votos[n] * pesos[n] for n in votos), votos, pesos

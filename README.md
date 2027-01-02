# Mesa XRPL

Protótipo de mesa com vários agentes para negociar XRP contra dólar no pool AMM nativo do XRP Ledger.
É um experimento. Não é recomendação de investimento, e a versão atual **reprovou** no backtest.

## Quem faz o quê

| Agente | Papel |
|---|---|
| Tendência | Compra quando o preço está acima das médias de 30 e 100 dias |
| Reversão | Compra longe abaixo da média de 20 dias, vende longe acima |
| Rebalanceador | Mantém metade em XRP, metade em dólar |
| Chefe | Junta os votos e dá mais peso a quem foi melhor nos últimos 90 dias |
| Risco | Veta, corta ou zera. Ninguém passa por cima dele |
| Executor | Envia ordem imediata com preço-limite (OfferCreate) |
| Diário | Grava cada decisão, voto e veto |

Regras do Risco: até 80% em XRP, até 25% por ordem, slippage até 1%, sem alavancagem e sem venda a descoberto.
Queda de 8% em um dia pausa as compras. Queda de 20% desde o pico zera a posição e trava a mesa.

## Como rodar

```
pip install -r requirements.txt
python -m pytest -q testes            # testes
python -m mesa backtest               # cerca de 4 minutos, grava saida/laudo_backtest.json
python -m mesa testnet conferir       # só leitura: a testnet responde e o ledger anda?
python -m mesa testnet preparar       # cria carteiras, token e pool com dinheiro de teste
python -m mesa testnet rodar          # 90 barras de preço real na testnet, grava o laudo
python -m mesa lp medir               # lê o histórico do pool real (sem carteira) e refaz o laudo de liquidez
python -m mesa lp laudo               # refaz só o laudo de liquidez
python -m mesa mainnet                # mostra o que falta; só liga com tudo aprovado
```

Na testnet, o robô "mercado" empurra o pool até o preço histórico de cada dia. Isso testa execução, custo e
falhas de rede. Não prova lucro: quem mede isso é o backtest.

`saida/carteiras_testnet.json` guarda sementes de teste. Nunca use essas carteiras na mainnet.

## Testnet na VPS

Precisa de Docker e saída liberada na porta 51234. Na pasta do projeto:

```
./rodar_testnet.sh
docker logs -f mesa-testnet
```

Estimativa: 30 a 50 minutos. O script roda em segundo plano e termina em `saida/resultado_testnet.zip`, sem as sementes.
Se a porta 51234 estiver fechada, use outro servidor da testnet com a variável `MESA_TESTNET_URL`.
Rodar de novo cria carteiras novas e apaga o diário da prova anterior.

## Outra linha: provedor de liquidez

`mesa/lp.py` só estuda, não assina nem envia ordem, e o laudo dele não conta para a trava da mainnet.
A renda é medida pelo crescimento de raiz(XRP x RLUSD) por LP token. Laudo atual: **reprovado** em 4 de 6 critérios.
A primeira medida vem de uma foto do pool (xrplwin.com e bithomp.com, 17/12/2026) e supõe renda constante. `lp medir`
troca essa foto pela série desde a criação do pool.

## Mesa da Noite

Oito agentes caçam tokens do XRP Ledger com preço real e dinheiro de mentira. `mesa/noite.py` não conhece carteira nem assina.
No Coolify, `mesa/noite_rede.py` repete cada ordem na **testnet** (veja abaixo).

| Agente | Papel |
|---|---|
| Faro | Acha token que rompeu a máxima de 2 dias com média curta acima da longa |
| Fluxo | Exige o dobro do volume típico da semana e pelo menos US$ 500 em 4 horas |
| Perito | Veta pool raso ou novo. Ao vivo, também emissor que pode criar mais, congelar ou tomar o token |
| Balança | No máximo 10% do patrimônio, 1,5% de impacto no preço e 3 posições |
| Gatilho | Simula a ordem no pool, com taxa e impacto |
| Freio | Sai 15% abaixo da entrada ou 20% abaixo do topo |
| Colheita | Vende metade com 50% de lucro |
| Escriba | Grava tudo |

```
python -m mesa noite replay     # velas reais de 5 tokens, grava saida/laudo_noite.json e saida/painel_noite.html
./rodar_noite.sh                # na VPS: uma volta a cada 4 horas, com painel em 127.0.0.1:8088
```

No Coolify: New Resource, repositório Git, Build Pack "Docker Compose", arquivo `/docker-compose.yml`. No serviço `noite`,
ponha o domínio com a porta interna, como `https://mesa.seudominio.com:8088`. Não precisa configurar variável nem chave.
A carteira de papel fica no volume `noite-dados` e sobrevive a novos deploys. Quem tiver o endereço vê o painel.

Para ver o painel da VPS no seu computador: `ssh -L 8088:127.0.0.1:8088 usuario@sua-vps` e abra http://localhost:8088.
O laudo do replay está **reprovado** e não conta para a trava da mainnet. Limites: 17 dias, 5 tokens escolhidos pelo volume de hoje
(o que favorece quem segurou), liquidez de hoje aplicada ao passado e saída conferida a cada 4 horas.
Preços: GeckoTerminal, 23/12/2026.

O XRP também é acompanhado e negociado em papel, com as mesmas regras das outras moedas. O preço vem do pool XRP/RLUSD.

### Registro na testnet

Com `MESA_TESTNET=sim` (já ligado no `docker-compose.yml`), a mesa cria duas contas de teste na torneira pública:

- **mesa**: começa com o mesmo saldo da carteira de papel e envia as ordens
- **mercado**: emite cópias de teste das moedas e do dólar, e oferece o preço real de cada ordem

Cada compra ou venda é um `OfferCreate` executado na DEX da testnet. Cada reunião deixa uma ata num memo, com o SHA-256 da linha
do diário. Os links para testnet.xrpl.org aparecem no painel. Isso prova execução e registro, não lucro nem liquidez: a contraparte
é nossa. Se a rede cair, a fila espera. Se a testnet for zerada, a mesa cria contas novas e os registros antigos somem.
As sementes de teste ficam em `saida/noite_testnet.json`, fora do Git e fora do painel. Nunca use essas contas na mainnet.

## Mesa 2

Roda ao lado da Mesa 1, no mesmo contêiner e em outro processo (`mesa/noite_dois.py`), com US$ 1.000, diário e carteira de teste próprios
em `saida/mesa2/`. Decide com a mesma leitura de mercado da Mesa 1 (`saida/noite_leitura.json`). Se cair, volta sozinha e a Mesa 1 não sente.
Regras fixadas em 29/12/2026, antes da primeira reunião:

1. Freio de plantão: confere o preço a cada 10 minutos e só vende se uma segunda leitura, um minuto depois, confirmar
2. Faro deixa passar moeda que subiu em 24h mais que o dobro da variação típica dela
3. Só olha moeda com pelo menos US$ 25 mil no pool e negócios em 3 das últimas 6 velas

O resto é igual à Mesa 1. São três mudanças juntas: a comparação mostra se o conjunto ajuda, não qual delas ajudou.
O placar (`placar.js`) compara as duas mesas e "XRP parado" a partir da primeira reunião da Mesa 2. Página: `/mesa2.html`.

Prova com o passado (`mesa/dois_passado.py`, resultado em `saida/mesa2/laudo.json`): até 166 dias de velas de 4 horas, com as mesmas regras, nas moedas mais
negociadas. Oito critérios escritos em 02/01/2027, antes do resultado. Roda uma vez no servidor, em processo à parte. A lista é a de hoje, o que favorece a mesa:
serve para reprovar, não para prometer lucro. A Mesa 1 faz a mesma prova, com os mesmos preços e critérios (`saida/laudo_passado.json`).

## Mesa 3: a dos picos

Só XRP contra RLUSD, em velas de 15 minutos (`mesa/picos.py`, dados em `saida/mesa3/`, página `/mesa3.html`), em processo próprio.
Regras fixadas em 29/12/2026, antes da primeira ordem. A frequência saiu de um passeio aleatório, sem olhar lucro.

- Compra com ordem no livro, 0,7% (ou uma oscilação típica de 4h) abaixo da média de 4 horas. Venda com ordem no livro, 1% acima
- Corte em 1,5% e prazo de 12 horas, a mercado, pagando a taxa do pool. 30% do dinheiro por vez
- Fica fora em queda de mais de 5% no dia, hora parada, depois de 4 compras ou 2 perdas no dia

Ordem no livro paga só a taxa da rede (0,00001 XRP), não a do pool XRP/RLUSD (0,315% em 29/12/2026). Empata com cerca de 64% de acerto.

**Versão 2 (29/12/2026), depois de uma revisão externa e antes da primeira compra.** Entrada e saída não mudaram. Mudou a medição:

- A ordem só vale se uma foto do livro real cruzar o nosso preço com tamanho suficiente, ou se o preço do pool passar dela pela taxa do pool
- O corte sai no pior entre o nível e o fechamento da vela
- `livro.jsonl` guarda uma foto por minuto do livro XRP/RLUSD da rede principal (só leitura)
- Prova com o passado (`mesa/picos_passado.py`): até 180 dias de velas reais, seis critérios escritos antes, caso rígido e otimista. Roda no servidor
- Julgamento em 100 apostas, ou antes se cair 15%. Aprovada só se a faixa de 90% do ganho médio ficar acima de zero e a mesa passar da meta
- O estado é gravado antes do diário, com a linha pendente: uma queda no meio não perde nem repete ordem
- Ao mudar a versão, o que rodou antes vai para `ensaio_*` e a contagem recomeça com contas de teste novas

O placar zera todas as mesas em US$ 1.000 quando a mais nova começa. A **meta** de cada mesa é quanto ela teria com a mesma fração média do
dinheiro parada em XRP (`mesa/placar.py`).

## Pronta para dinheiro real?

`/pronta.html` mostra, para cada mesa, o que falta antes de pensar em dinheiro real (`mesa/pronta.py`). Só informa: não muda regra nem abre a mainnet.
São dez critérios escritos em 02/01/2027: número de apostas, lucro, ganhar da meta, lucro sem as 3 melhores apostas, lucro com o triplo dos custos,
sorte descontada pelo número de ideias testadas, prova com o passado, carteira de testes batendo, limite de perda total e botão de parar tudo.
Cada ideia nova testada, aqui ou no Órbita, entra na lista `IDEIAS` e deixa o critério da sorte mais difícil.

## Trava da mainnet

Só liga com os dois laudos aprovados pela mesma versão do código e com estas variáveis no servidor:

- `MESA_MAINNET="ACEITO PERDER TODO O CAPITAL"`
- `MESA_TETO_USD`, no máximo 50
- `MESA_SEMENTE`, de uma carteira criada só para isto, com a linha de confiança do RLUSD já aberta

Mudou qualquer regra dos agentes, os laudos perdem a validade.

## O que o backtest supõe

- Uma decisão por dia, com dados até ontem e execução no preço de fechamento de hoje
- Taxa de 0,3% e pool com US$ 2 milhões de cada lado. Em 17/12/2026 o pool real tinha 0,315% e cerca de US$ 1,6 milhão de cada lado
- 1 RLUSD = 1 dólar

Preços: CoinMetrics até 23/05/2026 e Kraken de 24/05 a 16/12/2026.

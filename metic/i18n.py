"""The dashboard in Portuguese, without a second copy of the dashboard.

We talk in Portuguese and the repository is in English. Until now that meant
the one surface Joedson actually reads all day was the one surface written in
the language he does not work in - and the tooltips are the worst of it, since
they are where every measurement and every caveat lives. A tooltip nobody
reads is a caveat nobody applies.

So the English in `web.py` and `settings.py` stays the single source of truth,
and this module translates it on the way out.

Two different mechanisms, on purpose:

**The settings are translated by key.** `label` and `help` arrive as structured
data in the state payload, so they are looked up by the field's key and
swapped. Nothing can go wrong there that a missing key does not make obvious.

**The page is translated by exact substring.** The dashboard is one inline
`<script>` with its text built into string concatenations; keying every literal
would mean rewriting all 400 lines of it, and this page has already gone blank
twice from a quoting mistake. Replacing exact substrings in the served HTML
touches no syntax at all.

The risk of that approach is a stale key: someone edits the English, the
replacement silently stops matching, and the Portuguese quietly reverts. So
`missing()` reports every key that no longer appears in the page, and a test
fails on it. The brittleness is real; it is made loud rather than removed.

Several replacements deliberately carry the surrounding JavaScript with them -
an array of column headings is translated as an array, not as eight separate
words - so they contain quotes on purpose. What must never change is the
*parity* of the double quotes: a replacement may add a whole concatenated
segment (`"..." + "..."`, two more quotes) but may never add or drop a single
one, because then the literal it lives in ends somewhere else. Single quotes
do move - English possessives have apostrophes that Portuguese does not need -
and inside a double-quoted literal that is harmless.

`odd_quotes()` is the cheap structural guard; `node --check` over the finished
page in every language is the real one. Both exist because the cheap one still
runs on a machine with no node installed, and this page has gone blank twice.
"""

from __future__ import annotations

from typing import Any, Iterable

#: What can be asked for. Anything else falls back to English, because a
#: dashboard in a language nobody chose is worse than one in English.
LANGUAGES = ("en", "pt")

DEFAULT = "en"


def normalise(lang: str | None) -> str:
    lang = (lang or "").strip().lower()[:2]
    return lang if lang in LANGUAGES else DEFAULT


# --- the settings: label and help, by field key --------------------------

FIELDS_PT: dict[str, tuple[str, str]] = {
    "BANKROLL_SOL": (
        "Banca",
        "A conta inteira, em SOL. Toda aposta e medida contra ela."),
    "STAKE_PCT": (
        "Aposta inicial",
        "O que a PRIMEIRA entrada de um token compromete, como fracao da "
        "banca. 1% de 100 SOL e 1 SOL. Toda entrada seguinte aposta o que a "
        "anterior devolveu - e ai que o juro composto acontece."),
    "COMPOUND_BANKROLL": (
        "Compor a banca",
        "Dimensiona a primeira entrada de um token novo contra a banca "
        "inicial mais tudo o que foi realizado desde entao, em vez de contra "
        "o numero do primeiro dia para sempre. Uma escada ja compoe dentro do "
        "proprio token; isto e a mesma ideia um nivel acima. Perdas baixam "
        "exatamente como ganhos sobem - uma porcentagem que so cresce e uma "
        "catraca."),
    "STAKE_MAX_SOL": (
        "Teto da aposta",
        "Nenhuma entrada passa disto, por mais que a escada tenha composto. "
        "0 = sem teto."),
    "MAX_OPEN_TOKENS": (
        "Maximo de tokens ao mesmo tempo",
        "Quantas escadas podem rodar juntas. 0 = sem limite, que e o objetivo "
        "na fase de papel: um filtro estreito produz uma amostra pequena, e "
        "uma amostra pequena e o que este projeto ainda nao pode pagar."),
    "MAX_DAILY_LOSS_SOL": (
        "Limite de perda diaria",
        "Para tudo no dia com esta perda realizada. Muitas perdas pequenas e "
        "o modo de falha desta estrategia, e nenhum stop por operacao "
        "consegue ver isso. 0 = sem limite."),
    "MAX_ENTRIES_PER_TOKEN": (
        "Maximo de entradas",
        "Toda entrada conta, perdas inclusive. Um orcamento que as perdas "
        "gastam. 0 = desligado."),
    "MAX_WINS_PER_TOKEN": (
        "Maximo de ganhos",
        "So entradas vencedoras contam. Uma meta em vez de um orcamento - e "
        "mantem voce no token cerca de duas vezes mais tempo com 50% de "
        "acerto. 0 = desligado."),
    "MAX_LOSSES_PER_TOKEN": (
        "Maximo de perdas",
        "Desiste de um token depois deste tanto de entradas perdedoras, "
        "independente do que os orcamentos de entrada e de ganho digam. 1 "
        "significa um red e a escada acabou - uma janela de 15 entradas "
        "termina na primeira perda em vez de ir ate 15. Este limite e de um "
        "tipo diferente dos dois acima: aqueles sao orcamentos que a escada "
        "gasta, este encerra por evidencia. Se ajuda e genuinamente aberto - "
        "uma entrada perdedora pode ser o token te dizendo algo, ou pode ser "
        "o trailing de 5% disparando em ruido comum, e este banco ainda nao "
        "consegue separar os dois. Sai DESLIGADO; ligue e o grupo de controle "
        "responde. 0 = desligado, e perdas so custam um degrau."),
    "LADDER_FLOOR_PCT": (
        "Piso da escada",
        "Para uma escada que composta para baixo ate esta fracao da aposta de "
        "abertura. Compor para baixo para sempre e como uma banca morre sem "
        "que nenhuma operacao isolada pareca o problema. 0 = desligado."),
    "RUG_RETURN_PCT": (
        "Limiar de rug",
        "Uma entrada que devolve menos que esta fracao da aposta nao perdeu - "
        "o stop nunca executou, o que significa que o token nao pode ser "
        "vendido. Abandona o token. Com um trailing de 5% uma perda comum "
        "devolve ~95%, entao ha uma folga larga entre os dois. 0 = desligado."),
    "FEE_PCT": (
        "Taxa assumida por entrada",
        "Gas mais slippage, cobrados de toda entrada de papel. Com alvo de 5% "
        "isto e uma fatia grande do resultado, e um modelo que ignora taxa e "
        "um modelo que sempre funciona."),
    "TRAIL_PCT": (
        "Stop movel",
        "Uma ordem fazendo dois trabalhos: o pico comeca na entrada, entao "
        "uma posicao que nunca sobe para em -5%, e uma que faz pico em +15% "
        "sai em +9,25% - os 5% saem do pico, nao da entrada. Configuravel "
        "desde o primeiro dia porque se 5% sobrevive ao ruido de memecoin e "
        "exatamente o que a fase de papel tem que responder."),
    "TAKE_PROFIT_PCT": (
        "Realizar lucro",
        "Fecha a entrada inteira no momento em que ela sobe isto. Replicada "
        "sobre 756 caminhos gravados e a melhor entre as liquidadas, +17,15% "
        "contra +4,51% do trailing de 5% - mas leia a versao honesta antes de "
        "acreditar: as regras que parecem piores liquidaram muito menos "
        "entradas, e um trailing largo so fecha os colapsos, entao a media "
        "dele esta selecionada contra ele. O que esta regra definitivamente "
        "faz e limitar o corredor. 49 tokens passaram de +50% depois que "
        "nosso stop disparou, e um alvo de +20% abre mao de todos eles. "
        "0 = desligado."),
    "STOP_PCT": (
        "Stop fixo",
        "Fecha a entrada se ela cair isto abaixo do preco de ENTRADA - nao "
        "abaixo do pico, que e o trabalho do trailing. Existe porque a "
        "promessa do trailing nao e cumprida: um trailing de 5% entrega "
        "-6,28% na mediana e preenche mais de 5% abaixo do proprio stop em "
        "21% das saidas, porque o preco pula entre duas leituras. Um stop "
        "medido a partir da entrada nao consegue derivar. 0 = desligado."),
    "MAX_HOLD_MIN": (
        "Stop por tempo",
        "Fecha uma entrada depois destes minutos, seja qual for o preco. Um "
        "day trade que virou posicao nao e mais a estrategia. 0 = desligado."),
    "MAX_BUY_SHARE": (
        "Fracao maxima de compras",
        "Recusa um token onde esta fracao ou mais das operacoes recentes "
        "foram compras. Um token que so sobe esta sendo empurrado sem lado "
        "vendedor organico, e cada um deles que medimos devolveu o movimento "
        "inteiro - REK manteve 2% do pico, POKEMON 15%, NVIDIA 2%. E quase de "
        "graca: o teto custa 17 amostras de 2.560 e nao move o ganho medido "
        "em nada, entao esta aqui pelo mecanismo e nao por um numero. 94% das "
        "fitas unilaterais sao tokens parados que o filtro de atividade ja "
        "recusa. 0 = desligado."),
    "MIN_BUY_SHARE": (
        "Fracao minima de compras",
        "Recusa um token onde menos que esta fracao das operacoes recentes "
        "foram compras - ninguem esta comprando, entao nao ha movimento para "
        "operar. Medido em +2,3% de pico mediano abaixo de 0,45 contra +45% "
        "na faixa 0,55-0,65, mas essa separacao NAO sobrevive ao filtro de "
        "atividade, entao isto sai desligado. 0 = desligado."),
    "BLOWOFF_RATIO": (
        "Blow-off: media rapida sobre a lenta",
        "Recusa uma entrada quando a media de 60s esta este tanto acima da "
        "media de 300s E a inclinacao abaixo e mais ingreme que o ajuste de "
        "inclinacao. Essa combinacao e um topo de exaustao, e e a coisa mais "
        "clara que as medias moveis acharam: esses momentos chegam a +50% "
        "tanto quanto qualquer outro, e depois TERMINAM em -46,7%, com "
        "metade deles colapsando abaixo de -50%. Mesma alta, queda ruinosa. "
        "Precisa de historico de preco, entao so fala sobre um token que ja "
        "esta sendo precificado - que e a maioria das entradas, ja que uma "
        "escada faz varias. 0 = desligado."),
    "BLOWOFF_SLOPE_PCT": (
        "Blow-off: inclinacao",
        "A segunda metade do teste de exaustao, em porcento por minuto sobre "
        "a janela lenta. As duas condicoes tem que valer: razao alta sozinha "
        "e um token que apenas subiu, e inclinacao ingreme sozinha e um token "
        "que esta se movendo. Juntas sao um movimento vertical sem nada por "
        "baixo. 0 = desligado."),
    "DEAD_ZONE_VOL_PCT": (
        "Zona morta: volatilidade de 1 min abaixo de",
        "Recusa uma entrada quando as duas medias estao a menos de 3% uma da "
        "outra E o ultimo minuto variou menos que isto. Nada esta "
        "acontecendo - medido, esses momentos chegam a um pico mediano de "
        "4,6% contra 11,6% de todo o resto, e colapsam apenas 8% das vezes. "
        "Sao inofensivos, nao perigosos, e por isso isto sai DESLIGADO: "
        "libera uma vaga em vez de evitar uma perda, e ainda nao ha limite de "
        "vagas. Ligue junto com um teto de tokens abertos. 0 = desligado."),
    "MAX_SAME_TICKER": (
        "Outros contratos com o mesmo ticker",
        "Recusa um token cujo ticker ja apareceu neste tanto de OUTROS "
        "contratos dentro da janela abaixo. MCAT vestiu dezessete contratos "
        "numa tarde, dezesseis deles dentro de vinte minutos, cada um de uma "
        "carteira criadora diferente - uma fazenda clonando qualquer ticker "
        "que esteja em alta, com carteira nova por lancamento para nada "
        "ligar. SI vestiu treze. Leia a versao honesta antes de confiar: as "
        "copias NAO sao menos propensas a subir - medido, elas chegam a +50% "
        "tanto quanto qualquer coisa, porque pegam carona na atencao que o "
        "original conquistou. O que elas fazem e terminar pior: fim mediano "
        "-13,9% contra -9,4%, colapsos 21% contra 17%. Custa 14% do livro "
        "comprar isso. 0 = desligado."),
    "SAME_TICKER_WINDOW_MIN": (
        "Janela do ticker",
        "Ate quando olhar para tras procurando outros contratos vestindo o "
        "ticker. Um ticker reusado seis horas depois e coincidencia; dez "
        "dentro de vinte minutos e um enxame. 0 = olhar a rodada inteira, o "
        "que acabaria recusando toda palavra comum."),
    "MIN_LIQUIDITY_USD": (
        "Liquidez minima",
        "HIPOTESE, a ser substituida por dados. Abaixo de ~$4k e quase sempre "
        "golpe; $20k e uma margem larga acima disso. Liquidez fina significa "
        "que a saida custa mais que a vantagem - e liquidez e a unica coisa "
        "que um day trader sente por ultimo, no momento em que o stop nao "
        "acha ninguem do outro lado."),
    "ABANDON_LIQUIDITY_PCT": (
        "Abandonar abaixo de",
        "Como fracao do piso de entrada. Deliberadamente um numero diferente: "
        "uma linha so para os dois abandonaria e reentraria num token "
        "oscilando na fronteira, repetidas vezes."),
    "MAX_LIQUIDITY_USD": (
        "Liquidez maxima",
        "Recusa um token com MAIS liquidez que isto. A metade util da faixa e "
        "a metade baixa, o que demorou para eu acreditar: acima de $60k um "
        "token chegou a +50% apenas 2% das vezes. A essa altura o movimento "
        "que valia a pena ja aconteceu e o que sobrou e um token grande e "
        "lento. 0 = sem teto."),
    "MIN_SWAPS_RATE": (
        "Minimo de operacoes por minuto",
        "Medido entre duas olhadas, do screener, e de graca - que e o ponto. "
        "A checagem de profundidade na cadeia mede a mesma coisa com muito "
        "mais exatidao, mas custa duas chamadas RPC por candidato e o no "
        "publico limita. Isto afina a lista primeiro, entao a checagem cara "
        "so roda em tokens que poderiam passar nela. 50/min e onde a medicao "
        "vira: abaixo de 20/min o pico mediano de 30 minutos e +10%, na faixa "
        "50-120 e +39%. 0 = desligado."),
    "MIN_MARKET_CAP_USD": (
        "Capitalizacao minima",
        "HIPOTESE. Abaixo disto o livro nao absorve uma escada."),
    "MIN_AGE_MIN": (
        "Idade minima",
        "HIPOTESE. Um token mais novo que isto nao tem historico de preco "
        "para o trailing acompanhar, e seus primeiros minutos sao o jogo do "
        "sniper, nao o de um day trader."),
    "MAX_AGE_HOURS": (
        "Idade maxima",
        "0 = desligado. Aqui para quando os dados disserem que frescor "
        "importa."),
    "MAX_RUG_RATIO": (
        "Rug ratio maximo",
        "O teto do proprio rug ratio da GMGN. 0 = nao checar."),
    "MAX_TOP10_RATE": (
        "Concentracao maxima do top 10",
        "Nestas launchpads concentracao e a norma, entao isto nao e uma linha "
        "para tracar apertado - entre 0 e 0,5 a medicao e plana, e por isso "
        "ficou desligado muito tempo. O EXTREMO e outra coisa: em 0,85 ou "
        "mais a taxa de desastre mediu 28,6% contra 2,8% do livro inteiro. "
        "COSTCO e SpaceX marcavam 0,91 enquanto rug_ratio e is_honeypot "
        "marcavam 0, e este foi o unico campo que os descrevia. E barato - 7 "
        "de 2.262 entradas, 0,3% do livro. Nao e gerador de lucro; e um modo "
        "de falha removido. 0 = desligado."),
    "MAX_DEV_HOLD_RATE": (
        "Maximo em posse do time do lancamento",
        "O dev_team_hold_rate da GMGN: a fracao do supply que quem lancou "
        "ainda segura. Em 0,9 uma carteira consegue vender o float inteiro "
        "dentro da sua posicao, e nenhum stop alcanca isso - e um salto, nao "
        "uma queda. COSTCO marcava 0,9136 e SpaceX 0,9280 no momento em que "
        "cada um foi comprado, enquanto o rug_ratio marcava 0 nos dois. O "
        "rug_ratio e reportado DEPOIS do rug; este e reportado antes. "
        "0 = desligado."),
    "MIN_LOOKS": (
        "Olhadas antes de entrar",
        "Quantas vezes um token precisa ter sido visto antes de qualquer "
        "dinheiro entrar nele. Na PRIMEIRA olhada nao ha observacao anterior "
        "para medir uma taxa entre, entao swaps_rate e buy_share sao ambos "
        "desconhecidos e todo portao que os le passa por padrao - exatamente "
        "no momento em que um token e mais perigoso. Medido: entradas feitas "
        "na primeira olhada custam 3,5x mais por entrada que o resto (-0,087 "
        "SOL contra -0,025), sendo 12% do livro e 32% da perda. O custo e um "
        "intervalo de varredura de atraso. 0 = desligado, e os portoes de "
        "taxa ficam cegos em todo token novo."),
    "SKIP_WASH_TRADING": (
        "Pular wash trading",
        "A GMGN marca tokens cujo volume ela acredita ser fabricado. Esse "
        "volume e justamente o que um day trader esta tentando operar."),
    "DEPTH_CHECK": (
        "Checar o quanto o token esta movimentado",
        "Antes de entrar, le os swaps recentes do token direto da cadeia em "
        "vez de inferir uma taxa dos totais acumulados do screener. Duas "
        "chamadas, cerca de um segundo. Medido em 696 entradas pelo pico que "
        "o token alcancou nos 30 minutos apos a entrada: sem filtro o pico "
        "mediano foi +21,2%, e exigir 10 operacoes em 10 segundos deu +34,4%."),
    "DEPTH_WINDOW_SEC": (
        "Janela de operacoes",
        "Quanto tempo para tras contar operacoes. Curto o bastante para "
        "descrever o token agora e nao uma hora atras."),
    "MIN_TRADES_IN_WINDOW": (
        "Operacoes na janela",
        "Quantos swaps precisam ter acontecido nessa janela. Este e o filtro "
        "que funciona: 10 em 10 segundos quase dobrou o pico mediano. Repare "
        "que AUMENTAR piora - 30 em 10 segundos caiu para +30,7% e so 25% "
        "chegaram a +50%, porque seleciona tokens que ja passaram do "
        "movimento. 0 = desligado."),
    "MIN_MEDIAN_TRADE_USD": (
        "Operacao tipica de pelo menos",
        "O tamanho MEDIANO dos swaps na janela, lido do proprio saldo do "
        "token na pool. Uma contagem sozinha nao distingue dez operacoes de "
        "cinquenta centavos de dez operacoes de mil dolares, e nao sao o "
        "mesmo token. Medido num real: os swaps iam de $45 a $1.102 com "
        "operacoes de $0,58 ao lado. A mediana e usada em vez da media "
        "porque uma baleia sozinha nao deve responder por um livro morto. "
        "0 = desligado."),
    "MAX_TINY_SHARE_PCT": (
        "Maioria das operacoes abaixo de $5",
        "Quanto da janela pode ser feito de swaps abaixo de $5 antes de a "
        "atividade ser lida como ruido de robo e nao negociacao. Um token "
        "pode mostrar cem operacoes em dez segundos e todas serem poeira. "
        "0 = desligado."),
    "MIN_AVG_TRADE_USD": (
        "Menor media por operacao",
        "O tamanho medio dos swaps naquela janela. A operacao mediana neste "
        "banco e $43,84, entao isto e um piso logo acima do tipico - "
        "combinado com a contagem deu o melhor grupo medido: pico mediano de "
        "+42,1% e 41% chegando a +50%. DESLIGADO POR PADRAO ate a medicao de "
        "tamanho ser confiavel - veja o teto abaixo. 0 = desligado."),
    "MAX_AVG_TRADE_USD": (
        "Maior media por operacao",
        "Uma media alta significa POUCAS OPERACOES GRANDES, que e um token "
        "sendo movido e nao negociado. Medido: acima de $100 de media o pico "
        "mediano caiu para +11,8%, e acima de $300 nenhum token chegou a "
        "+50%. Este teto importa mais que o piso. DESLIGADO POR PADRAO: a "
        "medicao de tamanho ainda nao e confiavel - lida ao vivo devolveu "
        "$0,42 e $0,00 por operacao em tokens que claramente negociam por "
        "mais, porque uma conta de pool carrega transacoes que nao sao swaps. "
        "A contagem de operacoes nao depende disso. 0 = desligado."),
    "DEPTH_REQUIRED": (
        "Recusar quando ilegivel",
        "O que fazer quando a cadeia nao pode ser lida - nenhuma pool "
        "encontrada, ou o no nao respondeu. Desligado significa entrar assim "
        "mesmo pelas outras regras; ligado significa que um token que ninguem "
        "consegue medir e um token que ninguem deveria comprar."),
    "CONTROL_PCT": (
        "Grupo de controle",
        "Fracao dos tokens RECUSADOS para operar assim mesmo, de proposito, "
        "como controle. Sem isso o piso nao pode ser julgado: nao ha operacao "
        "nenhuma nos tokens que ele rejeitou, entao se $20k de liquidez era a "
        "linha certa nao tem evidencia em nenhuma direcao. Estas entradas sao "
        "marcadas, entao o estudo compara os dois grupos em vez de presumir "
        "que o filtro ajudou. 0 = sem grupo de controle, e sem jeito de "
        "descobrir."),
    "WATCH_MAX": (
        "Observar tokens recusados",
        "Quantos tokens RECUSADOS precificar sem opera-los. Todo filtro de "
        "entrada aqui e treinado numa amostra censurada: gravamos precos so "
        "de tokens que compramos, entao a regiao que o piso rejeita nao tem "
        "historico de preco e nao pode ser pontuada. Observar nao custa nada "
        "- a Jupiter aceita 50 mints por chamada e nao se importa se temos "
        "algum - e produz o mesmo rotulo de 30 minutos para um token recusado "
        "e para um comprado. 0 = desligado, e o conjunto de treino continua "
        "censurado."),
    "WATCH_MIN": (
        "Observar por",
        "Por quanto tempo um token observado continua sendo precificado. 30 "
        "minutos porque e a janela contra a qual toda medicao de entrada no "
        "vault e pontuada; mudar isto torna dados novos incomparaveis com os "
        "antigos. 0 = desligado."),
    "WATCH_SEC": (
        "Intervalo de precificacao da observacao",
        "Com que frequencia a lista de observacao e precificada. Ela nao "
        "precisa da cadencia que uma posicao aberta recebe: o feed avanca "
        "mais ou menos a cada 9 segundos, entao perguntar mais rapido so "
        "escreve linhas que a checagem de bloco descarta. Posicoes abertas "
        "nao sao afetadas - elas sao precificadas no relogio de Execucao, "
        "sempre, e uma observacao nunca pode atrasar uma."),
    "CONTROL_SAFETY": (
        "Controle ainda obedece a seguranca",
        "Uma entrada de controle pula os pisos de *julgamento* - liquidez, "
        "capitalizacao, idade - mas nunca os de seguranca. Comprar um "
        "honeypot conhecido pela ciencia nao e ciencia, e doacao."),
    "HUNT_FROM_POOLS": (
        "Coletar carteiras enquanto opera",
        "Toda checagem de entrada ja busca as transacoes da pool do token, "
        "para medir o tamanho dos swaps. Essas transacoes dizem quem fez cada "
        "um, e quem esta operando um token que passou no nosso proprio piso "
        "esta operando o nosso mercado. Entao as carteiras candidatas do modo "
        "mimetico chegam de graca - sem chamada a mais, sem espera a mais - e "
        "essa e a unica fonte delas que cresce com o quanto o bot ja esta "
        "fazendo, em vez de com quantas chamadas ele pode pagar. Desligado "
        "para de coletar; nao para de seguir quem ja e seguido."),
    "DT_WINDOW_HOURS": (
        "Julgar uma carteira sobre",
        "Quanto do historico da carteira na cadeia e lido para decidir que "
        "tipo de operador ela e. Mais curto reage mais rapido a uma carteira "
        "que esfriou e tem menos base; mais longo e mais estavel e pode "
        "recomendar alguem que parou de operar ontem. Os numeros medidos sao "
        "relatados contra o periodo em que a carteira foi REALMENTE vista, "
        "nao contra este numero - uma carteira cujo historico visivel inteiro "
        "dura vinte minutos nao esteve operando devagar por um dia."),
    "DT_PROFILE_TRADES": (
        "Transacoes lidas por carteira",
        "Quantas transacoes recentes de uma carteira ler ao perfila-la. Esse "
        "e o custo: uma chamada para a lista mais uma a cada doze transacoes, "
        "entao 60 da umas seis chamadas e alguns segundos no no publico. Mais "
        "e uma medicao melhor e uma caca mais lenta."),
    "DT_MAX_UNREAD_SHARE": (
        "Julgar leitura que perdeu no maximo",
        "Recusa DECIDIR sobre uma carteira quando essa fracao das transacoes "
        "dela nao pode ser lida, e a deixa como candidata para outra passada. "
        "O no publico responde um lote estrangulado com HTTP 200 e um 429 por "
        "item dentro dele, entao uma carteira movimentada volta parecendo "
        "parada - e julgar essa leitura a marca como 'nao opera' para sempre, "
        "por causa do limite de taxa de outra pessoa. 0 = julgar o que veio, "
        "que foi como isto errou."),
    "DT_MIN_ROUNDTRIPS": (
        "Ciclos completos no minimo",
        "Uma compra a partir do nada, seguida de vender tudo de novo. A "
        "definicao de day trader do PRD comeca aqui, e e o portao que faz "
        "mais trabalho: quem comprou tres coisas e ainda esta segurando nao "
        "mostrou uma unica decisao completa. Tambem e um chute - 6 e um "
        "numero que ninguem mediu ainda, e a historia deste projeto e que "
        "piso chutado sai errado nas duas direcoes. 0 = desligado."),
    "DT_MAX_HOLD_MIN": (
        "Tempo tipico de posicao abaixo de",
        "A mediana do tempo entre abrir uma posicao e fecha-la. Este e o "
        "ajuste que separa a Memetic do MemeSol: os alvos do MemeSol seguram "
        "por umas sessenta HORAS e o buscador dele chama de day trader "
        "qualquer coisa abaixo de vinte e quatro horas. Em 60 minutos isto "
        "recusa quase tudo que o MemeSol selecionou, que e exatamente a "
        "intencao. 0 = desligado."),
    "DT_MAX_TRANSFER_SHARE": (
        "Vendas sem compra por baixo, no maximo",
        "A lista de candidatas do MemeSol esta cheia de carteiras com 5 "
        "compras contra 131 vendas e 700% de ROI, e elas ficam magnificas em "
        "qualquer portao de filtragem. Nao sao operadores: receberam tokens - "
        "airdrop, divisao de taxa, distribuicao - e venderam, entao o lucro "
        "nao tem custo por baixo e nao ha nada para copiar, porque nunca "
        "houve uma compra. A cadeia mostra isso na cara, como uma venda a "
        "partir de um saldo que a carteira nunca foi vista pagando. "
        "0 = desligado, e este e o que eu deixaria ligado."),
    "DT_MIN_MEDIAN_PCT": (
        "Ciclo tipico no minimo",
        "O retorno mediano de um ciclo completo, em SOL, sobre o que ele "
        "realmente apostou. Mediana em vez de media de proposito: uma unica "
        "operacao enorme carrega uma media inteira, e as carteiras que ficam "
        "melhores numa media sao exatamente as que este projeto nao esta "
        "cacando. Sai DESLIGADO - uma carteira precisa ser medida antes que "
        "um piso sobre ela signifique alguma coisa, e este banco ainda nao "
        "mediu nenhuma. 0 = desligado."),
    "DT_MIN_WIN_RATE": (
        "Acerto no minimo",
        "Que fracao dos ciclos completos terminou no positivo. Sai DESLIGADO, "
        "e por um motivo que vale saber: taxa de acerto alta e a cara de uma "
        "carteira que realiza lucros minusculos e segura os prejuizos, que e "
        "a forma mais comum de parecer bom e perder dinheiro. Leia junto com "
        "o ciclo tipico, nunca sozinho. 0 = desligado."),
    "DT_MIN_MEDIAN_SOL": (
        "Entrada tipica no minimo",
        "Quanto a carteira costuma colocar numa posicao. Uma carteira "
        "operando um decimo de SOL ou esta testando, ou nao e alguem cujas "
        "decisoes carregam informacao. Sai DESLIGADO porque o numero certo "
        "aqui depende da banca com que se copia, e chutar excluiria as "
        "carteiras menores e mais rapidas que este projeto quer. "
        "0 = desligado."),
    "HUNT_PROFILE_PER_CYCLE": (
        "Carteiras perfiladas por passada",
        "Quantas candidatas sao lidas da cadeia a cada vez que a caca roda. "
        "Pequeno de proposito: copiar uma operacao e sempre mais urgente que "
        "achar uma carteira nova para copiar, e cada carteira custa umas seis "
        "chamadas de RPC. 0 = para de perfilar, o que deixa a coleta rodando "
        "e a pilha de candidatas crescendo."),
    "HUNT_INTERVAL_SEC": (
        "Cacar a cada",
        "O relogio proprio da caca. E trabalho de fundo que deve levar horas "
        "e custar nada, entao e limitado pelo relogio de parede e nao pelo "
        "ciclo - um ciclo dura poucos segundos, e rodar isto naquele relogio "
        "gastaria todo o orcamento de RPC em pesquisa."),
    "MIMIC_MAX_TARGETS": (
        "Carteiras seguidas ao mesmo tempo",
        "Quantos day traders consultar e copiar. Cada um custa uma chamada de "
        "RPC por passada quando esta quieto, entao subir isto e barato - o "
        "que de fato governa e por quantas opinioes diferentes a banca se "
        "espalha. O MemeSol segue uma ou duas e escolhe na mao porque vai "
        "gastar dinheiro de verdade; aqui e modo papel e o problema e tamanho "
        "de amostra, entao cinco e um ponto de partida e nao um numero "
        "pensado."),
    "MIMIC_AUTO_FOLLOW": (
        "Seguir os melhores automaticamente",
        "Promove carteiras perfiladas para a lista sem perguntar. Isto se "
        "afasta do MemeSol, onde adotar um alvo e sempre um clique, e a "
        "diferenca e o que esta em jogo: uma lista de cinco carteiras que eu "
        "escolhi na mao e uma amostra de cinco. DESLIGUE antes que isto opere "
        "de verdade - ai o botao do painel vira a unica entrada."),
    "MIMIC_RANK_BY": (
        "Escolher carteiras por",
        "edge = quantas vezes ela gira vezes o quao bem o giro tipico vai. "
        "consistency = taxa de acerto. speed = ciclos por hora. roundtrips = "
        "contagem crua. realized = total de dolares ganhos, que e a "
        "classificacao do MemeSol e esta aqui para comparar, nao para usar: "
        "uma carteira que fez $50.000 num token e perdeu em noventa outros "
        "lidera essa lista."),
    "MIMIC_DROP_QUIET_MIN": (
        "Largar carteira calada por",
        "Para de seguir uma carteira que nao opera ha esse tempo. Uma lista "
        "cheia de carteiras que eram day traders semana passada nao produz "
        "nada e parece perfeitamente saudavel, e o lugar que ela ocupa e "
        "lugar que uma carteira funcionando nao pode ter. 0 = seguir para "
        "sempre."),
    "MIMIC_POLL_SEC": (
        "Checar as carteiras a cada",
        "Com que frequencia cada carteira seguida e lida. Este e o tempo de "
        "reacao da copia, e ele e limitado pelo RPC publico a uns 570ms por "
        "chamada, entao cinco carteiras a cada 5s e confortavel e vinte a "
        "cada 1s nao e. O PRD deixa a decisao entre consulta e WebSocket para "
        "um numero medido e nao para uma discussao - o numero e a idade do "
        "sinal no painel, e ele e medido seja qual for este ajuste."),
    "MIMIC_POLL_TRADES": (
        "Transacoes lidas por checagem",
        "Quanto voltar quando a carteira andou ocupada desde a ultima olhada. "
        "As operacoes mais novas sao as unicas que ainda valem copiar, e o "
        "cursor anda de qualquer jeito, entao um acumulo nunca e relido."),
    "MIMIC_MIN_TARGET_SOL": (
        "Ignorar operacoes abaixo de",
        "Uma transacao do alvo que move menos SOL que isso nao e tratada como "
        "decisao. Abaixo do piso do chain.py nem chega a ser uma operacao - e "
        "um resgate, um recibo, um token que ela assinou sem pagar - e acima "
        "dele isto e um julgamento sobre se uma carteira colocando 0,02 SOL "
        "em algum lugar esta me dizendo alguma coisa. 0 = usar o piso que "
        "separa operacao de transferencia, e nada alem."),
    "MIMIC_MAX_SIGNAL_AGE_SEC": (
        "Sinal vale por",
        "Recusa uma compra copiada que ja ficou velha demais. Uma copia "
        "consistentemente noventa segundos atrasada nao e copia de nada - e "
        "comprar o que a propria compra da carteira fez com o preco, que e a "
        "unica operacao garantidamente do lado errado. A idade e gravada em "
        "toda operacao, recusada ou nao, entao o que este ajuste custa e "
        "mensuravel. 0 = desligado."),
    "MIMIC_MAX_OBSERVATION_AGE_SEC": (
        "Julgar contra olhada de no maximo",
        "Uma compra copiada e julgada pelo que o screener ja gravou sobre o "
        "token, e recusada quando esse registro esta velho. Perguntar a GMGN "
        "na hora custaria duas chamadas e nao uma - `token info` traz "
        "liquidez e idade mas NAO traz is_honeypot nem rug_ratio, que sao "
        "outra chamada com um terceiro conjunto de nomes de campo - e poria "
        "um payload diferente sob um piso medido em linhas de tendencia, o "
        "que e duas reguas dentro de uma regra. Isto e um limite de verdade: "
        "olhe `no_recent_look` nas recusas, e se ele dominar, a resposta e um "
        "screener mais largo e essa contagem e a prova para pagar por ele. "
        "0 = aceitar olhada de qualquer idade, que e pior do que parece."),
    "MIMIC_QUEUE_LIMIT": (
        "Compras copiadas tratadas por passada",
        "Quantas compras na fila processar de uma vez. A fila drena da mais "
        "antiga para a mais nova e tudo nela acaba tratado de um jeito ou de "
        "outro, entao isto so limita quanto trabalho uma passada faz."),
    "MODE": (
        "Modo",
        "manual = operar qualquer coisa que passe no piso. mimetic = copiar "
        "as entradas de um day trader encontrado na cadeia, com as minhas "
        "proprias saidas rodando por baixo."),
    "LIVE_TRADING": (
        "Operacao real",
        "Desligado = papel. Toda decisao continua rodando e sendo gravada; so "
        "o envio e pulado. Tambem precisa de METIC_ALLOW_LIVE=1."),
    "SCREEN_SEC": (
        "Cacar tokens a cada",
        "Com que frequencia o bot pede a lista de tendencias a GMGN e "
        "re-filtra. Uma chamada devolve ate 100 tokens descritos por inteiro "
        "- liquidez, capitalizacao, idade, holders, seguranca - entao e daqui "
        "que vem candidatos novos E onde todo token ja sendo operado tem a "
        "liquidez rechecada. E a unica chamada GMGN no laco, por isso e a "
        "lenta."),
    "PRICE_SEC": (
        "Reprecificar posicoes a cada",
        "Com que frequencia entradas abertas sao reprecificadas, que e "
        "exatamente o quao apertado o stop movel consegue segurar. A Jupiter "
        "precifica 50 tokens numa chamada gratuita, entao baixar isto nao "
        "custa nada - o limite e a velocidade real do mercado, nao a API."),
    "TICK_KEEP_DAYS": (
        "Guardar ticks por",
        "Cem tokens precificados a cada poucos segundos sao milhoes de linhas "
        "por dia. Uma semana e longo o bastante para qualquer media movel "
        "aqui e curto o bastante para o arquivo continuar abrivel. 0 = "
        "guardar tudo."),
    "STALE_PRICE_SEC": (
        "Sem negociar ha",
        "Quanto tempo um token pode passar sem uma unica operacao antes de o "
        "painel avisar. Isto NAO e um feed quebrado - ticks sao gravados uma "
        "vez por bloco, entao um tick velho significa que nada aconteceu "
        "naquele token, e o preco mostrado e o ultimo que alguem realmente "
        "pagou. A saude do proprio feed e medida separadamente e aparece como "
        "feed caiu quando ele e mesmo o problema."),
    "MAX_QUIET_MIN": (
        "Desistir apos silencio de",
        "Fecha uma posicao cujo token nao negocia ha este tempo. Um token que "
        "parou de negociar e uma posicao sem saida: o stop movel nao consegue "
        "disparar porque disparar precisa de um preco novo e nenhum esta "
        "vindo. Uma posicao ficou 2h53m num unico bloco enquanto o feed "
        "respondia na hora toda vez. Liquida no ultimo preco que alguem "
        "realmente pagou. Em 1 minuto isto dispara muito - o feed avanca mais "
        "ou menos a cada 9 segundos, entao um token sem bloco novo por um "
        "minuto parou de verdade, mas um token tambem pode ficar um minuto "
        "quieto e voltar. Veja a configuracao de abandono abaixo para o que "
        "isso custa. 0 = segurar para sempre."),
    "ABANDON_WHEN_QUIET": (
        "Nunca reentrar num token que ficou parado",
        "Quando uma posicao e fechada por silencio, poe o token na lista "
        "negra pelo resto da rodada em vez de so fechar a entrada. Um token "
        "que parou de negociar uma vez e um token cuja saida nao estava "
        "disponivel, e a escada reentraria nele assim que passasse no piso de "
        "novo - o que ele passa, porque o piso le os totais diarios do "
        "screener e um total diario nao fica parado. Saiba o que custa: isto "
        "e permanente na rodada, e um token que ficou um minuto parado e "
        "voltou nunca mais e operado. Desligado fecha a entrada e deixa o "
        "token elegivel."),
    "SCREEN_LIMIT": (
        "Tokens por varredura",
        "Quantos tokens em tendencia puxar por chamada. 100 e o maximo e "
        "custa o mesmo que 10."),
    "SLIPPAGE_PCT": (
        "Slippage",
        "Tolerancia de preco num swap, 0-100."),
    "PRIORITY_FEE": (
        "Taxa de prioridade",
        "SOL extra pago por transacao para ser incluido mais cedo. Valores "
        "tipicos sao milesimos de SOL - 0,001 ja e generoso. 0 = deixar a "
        "GMGN decidir, que e o padrao certo ate haver um motivo medido para "
        "nao deixar."),
}

#: The presets. Their `why` is the whole point of a preset button - it is the
#: claim the button is making - so leaving it in English defeats the reason
#: the buttons carry it at all.
PRESETS_PT = {
    "measured": (
        "Medida",
        "Cada limiar aqui foi medido na rodada 1 ou 2, e as partes que nao "
        "sobreviveram a um teste fora da amostra saem desligadas. O teto de "
        "liquidez e a peca que demorou mais para eu acreditar: acima de $60k "
        "um token chegou a +50% apenas 2% das vezes."),
    "blowoff-guard": (
        "Guarda de exaustao",
        "A unica coisa que as medias moveis disseram e que sobreviveu a ser "
        "contada um token por vez. Uma media de 60s 1,10x acima da de 300s E "
        "com inclinacao de 8%/min por baixo e um movimento vertical sem nada "
        "embaixo: esses momentos chegam a +50% tanto quanto qualquer outro e "
        "depois terminam em -46,7%, metade deles colapsando alem de -50%. "
        "Vale cerca de +2,0 no fim mediano e -1,7 na taxa de colapso, "
        "consistente em 40 divisoes disjuntas por token. Pouco, e nao vou "
        "vestir de mais do que e."),
    "chart-off": (
        "Sem regras de grafico",
        "Nada lido do historico de preco do proprio token. Esta e a linha de "
        "base honesta, nao um recurso: buscadas direito, as medias moveis nao "
        "acharam gatilho de entrada nenhum - a melhor combinacao moveu o pico "
        "mediano em -0,3pp quando cada token contou uma vez, e falhou numa "
        "divisao disjunta por token. Use para medir quanto a guarda acima "
        "vale de verdade."),
    "chart-strict": (
        "Guarda e zona morta",
        "A guarda de exaustao mais recusar momentos em que nada acontece - as "
        "duas medias a menos de 3% uma da outra e o ultimo minuto variando "
        "menos de 1%. Esses chegam a um pico mediano de 4,6% contra 11,6%, e "
        "colapsam apenas 8% das vezes: sao inofensivos, nao perigosos. "
        "Exclui-los libera uma VAGA, nao uma perda, entao so vale alguma "
        "coisa com um teto de tokens abertos definido. Sem ele isto custa "
        "entradas e nao compra nada."),
    "collect": (
        "Coletar",
        "Pisos de julgamento abertos, pisos de seguranca intocados. Para "
        "juntar amostra nao censurada, nao para ganhar dinheiro: um filtro "
        "estreito produz uma amostra pequena, e amostra pequena e o que este "
        "projeto nao pode pagar. Espere que perca - e o preco de descobrir "
        "onde o piso deveria estar."),
}


#: The settings groups, which are headings rather than fields.
GROUPS_PT = {
    "Capital": "Capital",
    "Ladder": "Escada",
    "Exit": "Saida",
    "Floor": "Piso",
    "Depth": "Profundidade",
    "Research": "Pesquisa",
    "Execution": "Execucao",
    "Mimetic": "Mimetico",
}


# --- the page: exact substrings, longest first ---------------------------
#
# Order matters. A short phrase that is also part of a long one would replace
# the fragment and leave the rest in English, so `PAGE_PT` is applied longest
# first and a test checks that doing so is idempotent.

PAGE_PT: dict[str, str] = {
    # the shell
    '<html lang="en">': '<html lang="pt">',
    '>theme</button>': '>tema</button>',
    '>refresh</button>': '>atualizar</button>',
    '>português</button>': '>english</button>',
    "<h2>Open entries</h2>": "<h2>Entradas abertas</h2>",
    "<h2>Ladders today</h2>": "<h2>Escadas de hoje</h2>",
    "<h2>Does the trail hold? ": "<h2>O stop movel esta segurando? ",
    "<h2>Exit rules, replayed over the same prices ":
        "<h2>Regras de saida, repassadas sobre os mesmos precos ",
    "<h2>Is the floor worth anything?</h2>": "<h2>O piso vale alguma coisa?</h2>",
    "<h2>Noise against the stop</h2>": "<h2>Ruido contra o stop</h2>",
    "<h2>What the floor refused ": "<h2>O que o piso recusou ",
    "<h2>Recent exits</h2>": "<h2>Saidas recentes</h2>",
    # the wallets panel
    "<h2>Wallets I am following</h2>": "<h2>Carteiras que estou seguindo</h2>",
    "<h2>Profiled and waiting ": "<h2>Perfiladas e esperando ",
    'm.rank_by ? "ranked by " + m.rank_by : ""':
        'm.rank_by ? "ordenado por " + m.rank_by : ""',
    "<h2>What the day-trade profile refused</h2>":
        "<h2>O que o perfil de day trade recusou</h2>",
    '"<b>Mimetic mode is on.</b> Entries come from the wallets below. The "':
        '"<b>O modo mimetico esta ligado.</b> As entradas vem das carteiras abaixo. O "',
    '+ "floor still refuses what it would refuse, and the exits are still "':
        '+ "piso continua recusando o que recusaria, e as saidas continuam "',
    '+ "mine - a day trader\'s exit is a signal, not an instruction."':
        '+ "minhas - a saida de um day trader e um sinal, nao uma ordem."',
    ': "<b>Mimetic mode is off</b>, so nothing here is being traded. The "':
        ': "<b>O modo mimetico esta desligado</b>, entao nada aqui esta sendo operado. A "',
    '+ "candidate pile still fills up: collecting wallets costs nothing "':
        '+ "pilha de candidatas continua enchendo: coletar carteiras nao custa nada "',
    '+ "and happens inside the entry check.")': '+ "e acontece dentro da checagem de entrada.")',
    '+ " Candidates " + (c.candidate || 0) + ", profiled " + (c.profiled || 0)':
        '+ " Candidatas " + (c.candidate || 0) + ", perfiladas " + (c.profiled || 0)',
    '+ ", following " + (c.following || 0) + ", rejected " + (c.rejected || 0)':
        '+ ", seguindo " + (c.following || 0) + ", recusadas " + (c.rejected || 0)',
    '+ ", dropped " + (c.dropped || 0) + "."': '+ ", largadas " + (c.dropped || 0) + "."',
    '? " Signal age over 24h: median <b>" + lag.median + "s</b>, worst "':
        '? " Idade do sinal em 24h: mediana <b>" + lag.median + "s</b>, pior "',
    '+ lag.worst + "s, over " + lag.n + " trade(s)."':
        '+ lag.worst + "s, sobre " + lag.n + " operacao(oes)."',
    ': " No copied trade has been read yet, so there is no signal age to "':
        ': " Nenhuma operacao copiada foi lida ainda, entao nao ha idade de sinal a "',
    '+ "report - which is not the same as it being fast.")':
        '+ "relatar - o que nao e a mesma coisa que ela ser rapida.")',
    '+ (m.queue ? " " + m.queue + " buy(s) waiting to be handled." : "")':
        '+ (m.queue ? " " + m.queue + " compra(s) esperando tratamento." : "")',
    "'<div class=\"empty\">No wallet is being followed. One appears here once a '":
        "'<div class=\"empty\">Nenhuma carteira esta sendo seguida. Uma aparece aqui quando uma '",
    "+ 'candidate has been read off the chain and cleared the day-trade '":
        "+ 'candidata e lida da cadeia e passa no perfil de '",
    "+ 'profile.</div>'; return; }": "+ 'day trade.</div>'; return; }",
    '+ ["Wallet", "Round trips", "Typical", "Hold", "Per hour", "Wins",':
        '+ ["Carteira", "Ciclos", "Tipico", "Posicao", "Por hora", "Acertos",',
    '"Copied", "Realised", "Without its best", ""]':
        '"Copiadas", "Realizado", "Sem a melhor", ""]',
    "'\\')\">drop</button></td>'": "'\\')\">largar</button></td>'",
    "'\\')\">follow</button></td>'": "'\\')\">seguir</button></td>'",
    "'<div class=\"empty\">Nothing profiled and waiting. Candidates are read off '":
        "'<div class=\"empty\">Nada perfilado e esperando. As candidatas sao lidas da '",
    "+ 'the chain a couple at a time, on the hunt\\'s own slow clock.</div>';":
        "+ 'cadeia de duas em duas, no relogio lento da propria caca.</div>';",
    '+ ["Wallet", "Seen", "Round trips", "Typical", "Mean", "Without its best",':
        '+ ["Carteira", "Vista", "Ciclos", "Tipico", "Media", "Sem a melhor",',
    '"Hold", "Per hour", ""].map(h => "<th>" + h + "</th>").join("")':
        '"Posicao", "Por hora", ""].map(h => "<th>" + h + "</th>").join("")',
    "'<div class=\"empty\">No wallet refused yet.</div>'; return; }":
        "'<div class=\"empty\">Nenhuma carteira recusada ainda.</div>'; return; }",
    '+ ["Wallet", "Seen", "Round trips", "Hold", "Why"]':
        '+ ["Carteira", "Vista", "Ciclos", "Posicao", "Por que"]',
    "<h2>Settings</h2>": "<h2>Configuracoes</h2>",
    "<h2>Strategy presets</h2>": "<h2>Estrategias prontas</h2>",
    'kind: { floor: "Screener and exits", chart: "Chart analysis" } };':
        'kind: { floor: "Screener e saidas", chart: "Analise grafica" } };',
    "Apply this preset? It overwrites the floor and exit settings. Bankroll, stake, safety floors and the control group are never touched.":
        "Aplicar esta estrategia? Ela sobrescreve as configuracoes de piso e de saida. Banca, aposta, pisos de seguranca e grupo de controle nunca sao tocados.",
    'presetDone: " settings changed",': 'presetDone: " configuracoes mudadas",',
    'presetSame: "Already set to that",': 'presetSame: "Ja esta assim",',

    # money cards
    '"Bankroll", sol(m.bankroll, 3)': '"Banca", sol(m.bankroll, 3)',
    '["Next new ladder"': '["Proxima escada nova"',
    '["Deployed", sol(m.deployed, 3)': '["Alocado", sol(m.deployed, 3)',
    '["Free", sol(m.free, 3)': '["Livre", sol(m.free, 3)',
    '["Realised today"': '["Realizado hoje"',
    '["Realised all"': '["Realizado total"',
    '["Fees paid"': '["Taxas pagas"',
    '["Closed", m.closed': '["Fechadas", m.closed',
    '["Observations"': '["Observacoes"',
    '["Ticks"': '["Ticks"',
    '["Abandoned", S.counts.abandoned + " of "':
        '["Abandonados", S.counts.abandoned + " de "',
    '"% won</span>"': '"% ganhas</span>"',
    '"</div>"\n          : \'<div class="k dim" style="text-transform:none">flat</div>\'':
        '"</div>"\n          : \'<div class="k dim" style="text-transform:none">plana</div>\'',
    '" total"': '" no total"',
    '"cycle " + ago(b.last_cycle) + " ago · "':
        '"ciclo ha " + ago(b.last_cycle) + " · "',
    "the runner has not completed a cycle yet":
        "o runner ainda nao completou um ciclo",

    # the trail study note
    '"The trail is not holding" : "The trail is holding"':
        '"O stop movel nao esta segurando" : "O stop movel esta segurando"',
    '"over " + t.samples + " stopped entries on a " + t.trail_pct + "% trail, the average "\n    + "loss came out at <b>"':
        '"em " + t.samples + " entradas paradas num trailing de " + t.trail_pct + "%, a perda "\n    + "media ficou em <b>"',
    '"</b> and the worst at <b>"': '"</b> e a pior em <b>"',
    '" away from where its own stop sat"': '" de onde o proprio stop estava"',
    '". A trail bounds a loss only as tightly as the feed refreshes — "\n           + "either price more often, or widen the trail so the gap is a smaller "\n           + "share of it."':
        '". Um trailing limita uma perda so tao apertado quanto o feed atualiza — "\n           + "ou precifique mais vezes, ou alargue o trailing para que o salto seja "\n           + "uma fracao menor dele."',

    # path badge
    " blocks, largest single move ": " blocos, maior movimento isolado ",
    "Every move was confirmed by the next block. ":
        "Todo movimento foi confirmado pelo bloco seguinte. ",
    '">gradual</span>': '">gradual</span>',
    "One reading carries much of this result and nothing ":
        "Uma unica leitura carrega boa parte deste resultado e nada ",
    "has contradicted it yet. ": "a contradisse ainda. ",
    '">jumped ': '">saltou ',
    "An excursion in this path fully retraced within ":
        "Uma excursao neste caminho voltou por inteiro em ",
    "seconds - a quote nobody could have traded at. ":
        "segundos - uma cotacao na qual ninguem poderia ter negociado. ",
    '">spiked</span>': '">pico falso</span>',
    "Too few blocks recorded yet to say anything.":
        "Blocos de menos gravados ainda para dizer qualquer coisa.",

    # health badge
    "The price feed has not answered for this ":
        "O feed de precos nao responde por este ",
    "token in ": "token ha ",
    ". This one is ours, not the token.": ". Esta e nossa, nao do token.",
    '">feed down</span>': '">feed caiu</span>',
    "Nobody has traded this token for ": "Ninguem negocia este token ha ",
    ". The feed is answering instantly - there is simply nothing ":
        ". O feed responde na hora - simplesmente nao ha nada ",
    "new to report. The price shown is the last one anyone really paid, and a ":
        "novo a relatar. O preco mostrado e o ultimo que alguem realmente pagou, e um ",
    "trailing stop cannot fire without a new one.":
        "stop movel nao dispara sem um novo.",
    '">not traded ': '">sem negociar ha ',
    'if (sec < 0) return "ever";': 'if (sec < 0) return "sempre";',

    # entries table
    "Nothing open. The runner enters when a token clears the floor.":
        "Nada aberto. O runner entra quando um token passa no piso.",
    '["Token", "Entry", "Now", "Peak", "Stop sits at", "From peak", "P&L", "Path", "Staked", "Age", ""]':
        '["Token", "Entrada", "Agora", "Pico", "Stop esta em", "Do pico", "Resultado", "Caminho", "Apostado", "Idade", ""]',
    'h === "Stop sits at"': 'h === "Stop esta em"',
    'h === "Path"': 'h === "Caminho"',
    '"Where the trailing stop currently sits, and what "\n              + "the position would return if it filled exactly there. The peak starts at "\n              + "entry, so this is the stop-loss too."':
        '"Onde o stop movel esta agora, e quanto a posicao "\n              + "devolveria se executasse exatamente ali. O pico comeca na entrada, "\n              + "entao isto e o stop-loss tambem."',
    '"How this position\'s number was built, so you never have "\n              + "to take a big percentage on faith. GRADUAL: every move was small enough "\n              + "that the next block agreed - BMW climbed 2.4x across 541 blocks with a "\n              + "largest single move of 1.02x. JUMPED: one reading carries much of the "\n              + "result and nothing has contradicted it yet. SPIKED: the path contains an "\n              + "excursion that fully retraced within seconds, which is what a quote nobody "\n              + "could trade at looks like - SCAM printed 15.8x for nine seconds."':
        '"Como o numero desta posicao foi construido, para voce nunca "\n              + "ter que aceitar uma porcentagem grande na fe. GRADUAL: todo movimento foi "\n              + "pequeno o bastante para o bloco seguinte concordar - a BMW subiu 2,4x ao "\n              + "longo de 541 blocos com movimento isolado maximo de 1,02x. SALTOU: uma "\n              + "leitura carrega boa parte do resultado e nada a contradisse ainda. PICO "\n              + "FALSO: o caminho tem uma excursao que voltou por inteiro em segundos, que "\n              + "e a cara de uma cotacao na qual ninguem poderia negociar - a SCAM imprimiu "\n              + "15,8x por nove segundos."',
    'title="Open this token\\\'s chart on GMGN">chart':
        'title="Abrir o grafico deste token na GMGN">grafico',
    '(S.money.live ? "sell" : "close")': '(S.money.live ? "vender" : "fechar")',

    # ladders table
    "No ladders today.": "Nenhuma escada hoje.",
    '[["Token", ""], ["Opening", "What this token\'s FIRST entry staked - a "\n        + "percentage of the bankroll at the time it opened."],':
        '[["Token", ""], ["Abertura", "O que a PRIMEIRA entrada deste token apostou - uma "\n        + "fracao da banca no momento em que abriu."],',
    '["Next stake", "What the NEXT entry in this token will stake: whatever the "\n        + "last one returned. This is the compounding, and it is per token."],':
        '["Proxima aposta", "O que a PROXIMA entrada neste token vai apostar: o que a "\n        + "ultima devolveu. Isto e o juro composto, e e por token."],',
    '["Entries", "How many entries this ladder has taken today, and how many are "\n        + "still in the market."],':
        '["Entradas", "Quantas entradas esta escada fez hoje, e quantas ainda "\n        + "estao no mercado."],',
    '["W / L", "Wins and losses among the entries that have closed."],':
        '["G / P", "Ganhos e perdas entre as entradas que fecharam."],',
    '["Realised", "Profit taken in this token today, after fees."],':
        '["Realizado", "Lucro tirado neste token hoje, depois das taxas."],',
    '["Fees", ""],': '["Taxas", ""],',
    '["State", "holding = an entry is open in the market. waiting = the ladder is "\n        + "free and will take its next entry the moment this token clears the floor "\n        + "again, which is checked once every screen interval. stopped or abandoned "\n        + "= it is finished, for the reason shown."]]':
        '["Estado", "segurando = uma entrada esta aberta no mercado. esperando = a escada "\n        + "esta livre e fara a proxima entrada assim que este token passar no piso "\n        + "de novo, o que e checado uma vez por intervalo de varredura. parada ou "\n        + "abandonada = terminou, pelo motivo mostrado."]]',
    '">holding</span>': '">segurando</span>',
    '">waiting for the next entry</span>': '">esperando a proxima entrada</span>',
    '" (" + l.open_entries + " open)"': '" (" + l.open_entries + " abertas)"',

    # trail table
    '"· " + t.samples + " stopped entries"': '"· " + t.samples + " entradas paradas"',
    "No entry has stopped out yet. This is the first question the ":
        "Nenhuma entrada foi parada ainda. Esta e a primeira pergunta que a ",
    "'paper phase has to answer: does a ' + t.trail_pct + '% trail actually bound the loss?</div>'":
        "'fase de papel tem que responder: um trailing de ' + t.trail_pct + '% realmente limita a perda?</div>'",
    '["Measure", "Value", "What it means"]': '["Medida", "Valor", "O que significa"]',
    '[["Trail setting", pct(-t.trail_pct), "what the stop promises"],':
        '[["Trailing configurado", pct(-t.trail_pct), "o que o stop promete"],',
    '["Average loss", pct(t.avg_loss_pct), "what a stopped entry actually returned"],':
        '["Perda media", pct(t.avg_loss_pct), "o que uma entrada parada realmente devolveu"],',
    '["Worst loss", pct(t.worst_loss_pct), "the tail, which is what compounds against you"],':
        '["Pior perda", pct(t.worst_loss_pct), "a cauda, que e o que composta contra voce"],',
    '["Average fill gap", pct(t.avg_gap_pct), "how far past its own stop each exit filled"],':
        '["Salto medio na execucao", pct(t.avg_gap_pct), "o quanto cada saida executou alem do proprio stop"],',
    '["Worst fill gap", pct(t.worst_gap_pct), "the price gapping between two polls"]]':
        '["Pior salto na execucao", pct(t.worst_gap_pct), "o preco pulando entre duas leituras"]]',

    # rules table
    '"· " + rows[0].entries + " entries"': '"· " + rows[0].entries + " entradas"',
    "Not enough recorded price history yet. Every tick is kept, so ":
        "Historico de precos gravado ainda insuficiente. Todo tick e guardado, entao ",
    "'each exit rule can be scored against the same real paths without trading anything.</div>'":
        "'cada regra de saida pode ser pontuada sobre os mesmos caminhos reais sem operar nada.</div>'",
    '[["Rule", ""], ["Per entry", "Stake the same amount on every entry and "':
        '[["Regra", ""], ["Por entrada", "Apostar o mesmo em toda entrada e "',
    '"average the results - which is what the bot does: about a SOL per "\n        + "entry, twenty live at once. This column used to multiply all the "\n        + "entries together, as if the whole bankroll went into one trade and "\n        + "then into the next. That is what printed 2,637x beside a +0.68% "\n        + "median."],':
        '"tirar a media - que e o que o bot faz: cerca de um SOL por "\n        + "entrada, vinte vivas ao mesmo tempo. Esta coluna ja multiplicou todas "\n        + "as entradas, como se a banca inteira entrasse numa operacao e depois "\n        + "na seguinte. Foi isso que imprimiu 2.637x ao lado de uma mediana de "\n        + "+0,68%."],',
    '["Without its best", "The same figure with the single entry that "\n        + "contributed most removed. If the two columns are far apart, the rule "\n        + "was not measured on hundreds of entries - it was measured on one."],':
        '["Sem a melhor", "O mesmo numero com a unica entrada que mais "\n        + "contribuiu removida. Se as duas colunas estao distantes, a regra nao "\n        + "foi medida em centenas de entradas - foi medida em uma."],',
    '["Settled", "The average over the entries this rule actually CLOSED, "\n        + "and the count it closed them from. Read it with care in both "\n        + "directions: a rule that has closed almost nothing is not being "\n        + "compared at all, and a wide trail only closes the collapses - its "\n        + "winners are still open, so its settled average is selected against "\n        + "it. Neither column is the answer on its own."],':
        '["Liquidado", "A media sobre as entradas que esta regra realmente FECHOU, "\n        + "e de quantas fechou. Leia com cuidado nas duas direcoes: uma regra que "\n        + "fechou quase nada nao esta sendo comparada, e um trailing largo so "\n        + "fecha os colapsos - as vencedoras dele continuam abertas, entao a media "\n        + "liquidada esta selecionada contra ele. Nenhuma coluna responde sozinha."],',
    '["Median", ""], ["Best", ""], ["Worst", ""],':
        '["Mediana", ""], ["Melhor", ""], ["Pior", ""],',
    '["Win rate", "Counted over every entry, marking the unresolved ones to "\n        + "the last price seen."],':
        '["Taxa de acerto", "Contada sobre toda entrada, marcando as nao resolvidas "\n        + "no ultimo preco visto."],',
    '["Fired", "How many entries this rule actually closed. The rest are "\n        + "still open and scored where they stand, so a rule that rarely fires "\n        + "is largely reporting unrealised paper."]]':
        '["Disparou", "Quantas entradas esta regra realmente fechou. O resto segue "\n        + "aberto e pontuado onde esta, entao uma regra que dispara pouco esta em "\n        + "boa parte relatando papel nao realizado."]]',
    '" too few"': '" poucas"',
    "Entry by entry, where a total hides the story":
        "Entrada por entrada, onde um total esconde a historia",
    '"One entry can decide the whole comparison. Read this before believing "\n                + "the totals above - a single rug or a single runner moves an "\n                + "average further than every other row put together."':
        '"Uma entrada pode decidir a comparacao inteira. Leia isto antes de acreditar "\n                + "nos totais acima - um unico rug ou um unico corredor move uma "\n                + "media mais que todas as outras linhas juntas."',

    # floor study
    '"A filter cannot be judged from the trades it allowed. So a share "\n    + "of the tokens the floor REFUSES gets traded anyway, tagged as a control - "\n    + "safety refusals excluded, since buying a known honeypot for science is "\n    + "not science. If the control group does as well as the floor group, the "\n    + "floor is costing opportunities and buying nothing."':
        '"Um filtro nao pode ser julgado pelas operacoes que ele permitiu. Entao uma "\n    + "fracao dos tokens que o piso RECUSA e operada assim mesmo, marcada como "\n    + "controle - recusas de seguranca de fora, porque comprar um honeypot "\n    + "conhecido pela ciencia nao e ciencia. Se o grupo de controle vai tao bem "\n    + "quanto o grupo do piso, o piso esta custando oportunidades e comprando nada."',
    "Waiting for control entries": "Esperando entradas de controle",
    "'. Set <b>Control group</b> above 0 in the Floor settings and '\n      + 'the comparison fills in as they close.</div>'":
        "'. Ponha <b>Grupo de controle</b> acima de 0 nas configuracoes de Piso e '\n      + 'a comparacao se preenche conforme elas fecham.</div>'",
    '["Group", "Entries", "Average", "Win rate", "Worst", "Total"]':
        '["Grupo", "Entradas", "Media", "Taxa de acerto", "Pior", "Total"]',
    "Control entries by the reason ": "Entradas de controle pelo motivo ",
    "'they were refused'": "'da recusa'",
    '"Which specific floor was wrong. A refusal "\n             + "reason whose control trades do well is a floor set too tight."':
        '"Qual piso especifico estava errado. Um motivo de recusa "\n             + "cujas operacoes de controle vao bem e um piso apertado demais."',
    '["Refused for", "Entries", "Average", "Wins"]':
        '["Recusado por", "Entradas", "Media", "Ganhos"]',

    # noise
    "Not enough ticks yet. A token needs a few minutes of price history ":
        "Ticks insuficientes ainda. Um token precisa de alguns minutos de historico ",
    "'before its noise can be measured against the stop.</div>'":
        "'antes que o ruido dele possa ser medido contra o stop.</div>'",
    '["Token", "1m range" , "5m move", "Trend", "Ticks", "Verdict"]':
        '["Token", "Faixa 1m" , "Movimento 5m", "Tendencia", "Ticks", "Veredito"]',
    '">unknown</span>': '">desconhecido</span>',
    '">noise wider than the stop</span>': '">ruido maior que o stop</span>',
    '">stop is outside the noise</span>': '">stop esta fora do ruido</span>',

    # refusals + exits
    "Nothing refused yet.": "Nada recusado ainda.",
    '["Reason", "Count", "Avg liquidity", "Avg market cap", "Example"]':
        '["Motivo", "Contagem", "Liquidez media", "Capitalizacao media", "Exemplo"]',
    "Nothing closed yet.": "Nada fechado ainda.",
    '["Token", "Staked", "Returned", "Result", "Gap from stop", "Why", "When"]':
        '["Token", "Apostado", "Devolvido", "Resultado", "Salto do stop", "Motivo", "Quando"]',

    # settings + toasts
    ">save settings</button>": ">salvar tudo</button>",
    'const T = { saved: "Saved:",': 'const T = { saved: "Salvo:",',
    "saved as you change them — the button is for all at once":
        "salvas conforme voce muda — o botao e para todas de uma vez",
    '"Nothing changed"': '"Nada mudou"',
    '"Submit a market sell for this entry now?\\n\\nThis spends real money and "\n      + "cannot be undone."':
        '"Enviar uma venda a mercado para esta entrada agora?\\n\\nIsto gasta dinheiro "\n      + "de verdade e nao pode ser desfeito."',
    '"Close this paper entry at the current price?\\n\\nNothing is sent to any "\n      + "exchange - it settles the entry in the ladder at the last price seen."':
        '"Fechar esta entrada de papel no preco atual?\\n\\nNada e enviado a nenhuma "\n      + "corretora - liquida a entrada na escada pelo ultimo preco visto."',
    'toast("Closed")': 'toast("Fechada")',
    '"Could not reach the dashboard: "': '"Nao consegui falar com o painel: "',
}


def odd_quotes(key: str, value: str) -> bool:
    """Does this translation change the number of double quotes by an odd
    amount?

    Several of these replace whole fragments of JavaScript - an array of
    column headings is translated as an array - so quotes inside them are
    deliberate, and a translation may legitimately add a concatenated segment
    and with it two more quotes. What is never legitimate is an odd change:
    one quote added or dropped ends the string literal somewhere else, which
    is precisely how this page went blank the first time.

    Single quotes are not counted. English possessives carry apostrophes that
    Portuguese does not need, and inside a double-quoted literal an apostrophe
    is just a character.
    """
    return (value.count('"') - key.count('"')) % 2 != 0


def missing(page: str) -> list[str]:
    """Keys that no longer appear in the page.

    The cost of translating by substring: edit the English and the Portuguese
    silently reverts. This makes that loud. A test fails on a non-empty list,
    naming the phrase whose translation has gone stale.
    """
    return [key for key in PAGE_PT if key not in page]


def translate_page(page: str, lang: str) -> str:
    """Apply the page translations, longest key first.

    Longest first because a short phrase can be a fragment of a long one, and
    replacing the fragment would leave the rest of the sentence in English -
    the sort of half-translated string that looks like a typo rather than a
    bug.
    """
    if normalise(lang) == DEFAULT:
        return page
    for key in sorted(PAGE_PT, key=len, reverse=True):
        page = page.replace(key, PAGE_PT[key])
    return page


def translate_fields(fields: Iterable[dict], lang: str) -> list[dict]:
    """Swap `label` and `help` on the settings payload, by field key.

    A key with no translation keeps its English, which is the right failure:
    a new setting appears in English until somebody translates it, rather than
    appearing blank or not appearing at all.
    """
    fields = [dict(f) for f in fields]
    if normalise(lang) == DEFAULT:
        return fields
    for field in fields:
        found = FIELDS_PT.get(field.get("key", ""))
        if found:
            field["label"], field["help"] = found
        # The group has to move with the field. The dashboard buckets fields
        # by `group` and then walks the `groups` list to render them, so
        # translating one and not the other leaves every heading pointing at
        # nothing. `byGroup[group]` came back undefined and `.map` threw, and
        # the page died after the first heading - "Capital", the one word that
        # happens to be identical in both languages, which is exactly why it
        # looked like a rendering glitch rather than a lookup failure.
        field["group"] = GROUPS_PT.get(field.get("group", ""), field.get("group", ""))
    return fields


def translate_presets(rows: Iterable[dict], lang: str) -> list[dict]:
    """Swap a preset's label and its reason, by key.

    An untranslated preset keeps its English, which is the right failure: a
    new one should appear in English until somebody translates it rather than
    appearing blank or not appearing at all.
    """
    rows = [dict(r) for r in rows]
    if normalise(lang) == DEFAULT:
        return rows
    for row in rows:
        found = PRESETS_PT.get(row.get("key", ""))
        if found:
            row["label"], row["why"] = found
    return rows


def translate_groups(groups: Iterable[str], lang: str) -> list[str]:
    """The headings. `translate_fields` must translate each field's own
    `group` with the same table, or the two stop agreeing and the dashboard
    indexes a bucket that is not there."""
    if normalise(lang) == DEFAULT:
        return list(groups)
    return [GROUPS_PT.get(g, g) for g in groups]


def untranslated_fields(keys: Iterable[str]) -> list[str]:
    """Settings that have no Portuguese yet. A test reports rather than fails
    on these, because a new setting should not block a commit - but a silent
    English tooltip in a Portuguese dashboard should not be invisible either.
    """
    return [key for key in keys if key not in FIELDS_PT]

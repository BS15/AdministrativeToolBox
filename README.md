# AdministrativeToolBox

Aplicacao standalone em HTML + JavaScript para uso direto no navegador.

## Escopo atual

Este repositorio roda 100% no navegador. As entradas HTML ficam na raiz do projeto e apenas as bibliotecas JavaScript permanecem em pasta.

- `app.html` - launcher com todas as ferramentas
- `payments-report-extraction.html` - entrada standalone de Extração de Pagamentos
- `efd-reinf.html` - entrada standalone de EFD-Reinf
- `diarias.html` - entrada standalone de Diarias
- `boleto-extraction.html` - entrada standalone de Extração de Boletos
- `conciliacao-pagamentos.html` - entrada standalone de Conciliação de Pagamentos
- `pix-copia-e-cola.html` - entrada standalone de Pix Copia e Cola → Excel
- `conciliacao-impostos.html` - entrada standalone de Conciliação de Impostos (abas Por conta e COSIRF)
- `vendor/js/xlsx.full.min.js`
- `vendor/js/jszip.min.js`
- `vendor/js/pdf.min.js`
- `vendor/js/pdf.worker.min.js`

## Funcionalidades

| Ferramenta | Entrada | Saida |
|---|---|---|
| SISCAC -> CSV | Relatorio PDF do SISCAC | CSV de pagamentos |
| EFD-Reinf -> ZIP | Planilha `.xlsx` ou `.csv` | ZIP com XMLs |
| Diarias Lote -> SCD PDF | CSV de diarias | ZIP com PDFs SCD |
| Diaria Individual -> SCD PDF | Formulario web | PDF SCD |
| Boletos PDF -> CSV | PDF com um boleto por pagina | CSV com codigos extraidos e status por pagina |
| Conciliação de Pagamentos | Razão da conta bancária (`.csv`) + planilha de fluxo de caixa (`.xlsx`) | Pendências na tela + XLSX com o resultado |
| Pix Copia e Cola -> XLSX | Um ou mais PDFs de solicitação de pagamento (PagTesouro) | Planilha única com nº de referência, valor e código Pix de cada PDF |
| Conciliação de Impostos | Razão (`.csv`) de contas de impostos a recolher; na aba COSIRF, os 5 razões federais | Lançamentos sem par e conferência do saldo anterior na tela + XLSX |
| EFD-Reinf -> Receita (`reinf-sender/`, Python) | ZIP gerado pelo EFD-Reinf | Lotes assinados enviados, protocolos e recibos |

## Conciliação de Pagamentos

Ferramenta auxiliar da contadoria. Entradas:

1. **Razão** da conta bancária em CSV (separador `;`), com as colunas Data, Histórico Padrão / Credor / Complemento, Número do Lançamento, Registro Contábil, Débito e Crédito.
2. **Planilha de fluxo de caixa** (`.xlsx`) com a seção `PAGAMENTOS` (título sozinho na linha, depois DATA / HISTÓRICO / DÉBITO / CRÉDITO / SALDO, até a linha `TOTAL ...`).

O que faz:

- Soma, por **nº de pagamento** (`N° Pagamento: 2026PG02184` no histórico), o valor total de cada processo (crédito − débito na conta bancária).
- Para o registro contábil **51.001** (configurável), calcula a arrecadação de cada dia: débito − crédito. Se a planilha tiver a seção `RECEBIMENTO ANUIDADES`, confere dia a dia.
- Procura, para cada processo, a linha correspondente em `PAGAMENTOS`: valor exato; vários processos somados numa linha; um processo dividido em várias linhas (mesmo fornecedor); valor próximo (tolerância configurável, apontado como divergente); linhas que batem com lançamentos sem nº de pagamento (ex.: suprimento de fundos).
- **Suprimento de fundos** é regra especial, fora da soma por nº de pagamento: a soma dos lançamentos do razão com "suprimento de fundos" no histórico deve bater com a soma das linhas de PAGAMENTOS que começam com "SUPRIMENTO(S)" (ex.: `SUPRIMENTOS MÊS`).
- Aponta o que não encaixa e compara os totais: Σ processos × Σ PAGAMENTOS e Σ arrecadação × recebimentos.
- Para linhas de PAGAMENTOS sem processo no razão (em geral pagamentos devolvidos), procura um crédito de mesmo valor em `REEMBOLSOS E DEPÓSITOS EM GERAL`, até 31 dias depois, e mostra a devolução encontrada.

## Manual EFD-Reinf

- Consulte o manual completo em `MANUAL_EFD_REINF.md`.
## Conciliação de Impostos

Confere contas de impostos retidos a recolher no razão (`.csv`, mesmo formato da Conciliação de Pagamentos: colunas Data, Histórico, Número do Lançamento, Registro Contábil, Débito, Crédito). Em cada conta, o **crédito** é a retenção lançada e o **débito** é o recolhimento. Cada conta é conciliada separadamente, com as mesmas regras nas duas abas:

- **Débito × crédito:** casamento por valor exato. Cada débito quita o crédito de mesmo valor mais antigo ainda em aberto, desde que lançado **antes** do débito: em data anterior ou, no mesmo dia, com nº de lançamento menor.
- **Sem par:** débitos sem crédito anterior (em regra, recolhimentos de retenções do exercício anterior) e créditos não recolhidos (em regra, retenções do fim do período) são listados um a um, com data, nº do lançamento, registro contábil, valor e histórico.
- **Saldo anterior:** os débitos sem crédito anterior são atribuídos ao saldo anterior da conta (retenções do exercício anterior ainda não recolhidas; as de restos a pagar, pagos em janeiro, entram no recolhimento da competência de janeiro) em ordem cronológica, enquanto couberem nele. Esses débitos ficam destacados em azul ("saldo anterior") na lista de sem par e na coluna Situação do XLSX. O quadro do saldo anterior mostra quanto do saldo não foi recolhido no período e os débitos sem crédito que não cabem no saldo (ajustes, lançamentos indevidos), em vermelho. Para saber exatamente quais débitos quitam o saldo é preciso o razão do exercício anterior.
- **Totalizador dos sem par:** quantidade e soma dos débitos sem par (sem contar os débitos do saldo anterior) e dos créditos sem par, por conta (e total na aba COSIRF); também na aba "Totalizador sem par" do XLSX.
- Confere a soma lida com a linha "Totais" do relatório. Os pares ficam numa lista recolhida na tela e na aba "Pares" do XLSX.

### Aba "Por conta (INSS, ISS…)"

Um razão com uma ou mais contas (ex.: INSS A RECOLHER). Um bloco por conta na tela; XLSX nomeado com a conta e o exercício (ex.: `Conciliacao_2.1.2.1.01.01.002_ISS_A_RECOLHER_2026.xlsx`), com as abas Resumo, Sem par e Pares.

### Aba "COSIRF · federais retidos"

Selecione de uma vez os razões das 5 contas de retenções federais (4 por tributo, código individual, e 1 agregada, IN RFB 1.234, código único). Cada arquivo é identificado pela descrição da conta no cabeçalho do razão ("Descrição:"), e a tela mostra qual arquivo caiu em qual conta. Conta que não é COSIRF é conciliada mesmo assim e apontada no aviso.

- COSIRF - IRRF A RECOLHER
- COSIRF - CSLL A RECOLHER
- COSIRF - COFINS A RECOLHER
- COSIRF - PIS A RECOLHER
- COSIRF - IRRF/COFINS/CSLL/PIS A RECOLHER (agregado)

Resumo único das 5 contas, quadro do saldo anterior por conta e lista única dos lançamentos sem par, com a conta de cada um. XLSX nomeado com o tributo e o exercício (ex.: `Conciliacao_COSIRF_2026.xlsx`, ou `Conciliacao_2.1.2.1.01.01.008_COSIRF_-_PIS_A_RECOLHER_2026.xlsx` com uma conta só), com as abas Resumo, Saldo anterior, Sem par e Pares. Pode rodar com menos de 5 arquivos; a mesma conta em dois arquivos dá erro.

### Aba "Pagamentos × Razão"

Entradas: o **relatório de pagamentos** do SISCAC (`.csv`: blocos "Pago - dd/mm/aaaa" com Tipo da Guia, Nº da Guia e Valor, e itens com Nº Processo, Credor, Imposto, Nota Empenho, Nº Lançamento, Data e Valor) e os **razões** das contas de impostos a recolher (vários de uma vez).

Algoritmo determinístico, chave = **nº do lançamento**:

1. Lê as guias e os itens com Imposto preenchido; confere se a soma dos itens dá o valor da guia.
2. Lê os débitos (recolhimentos) de todos os razões e concilia cada conta (débito × crédito).
3. **Conta certa** de cada item, pelo campo Imposto: a conta de mesmo nome ("IRRF A RECOLHER" = conta IRRF A RECOLHER; "INSS A RECOLHER" = INSS); "IRRF/COFINS/CSLL/PIS A RECOLHER" = COSIRF agregado, que aceita também as contas COSIRF de um tributo só; "ISS - PMx" = conta de ISS.
4. Cada item: **OK**; **pagamento sem débito nos razões**; **recolhimento na conta errada** (só o débito está noutra conta); **retenção e recolhimento na conta errada** (o débito está pareado com a retenção na mesma conta errada: o saldo não muda, mas o imposto está mal classificado); **valor diferente**; **conta não enviada**. Débito dos razões sem item de imposto no relatório e que não é ajuste: se o nº está no relatório num item sem o campo Imposto (ex.: credor RECEITA FEDERAL, INSS Terceiros), **aviso** "pago sem o campo Imposto"; senão, dentro do período, **débito sem pagamento no relatório**. **Data diferente** (data do item × data do razão, com os dias) também é aviso, não divergência. A soma dos itens de imposto é conferida com o rodapé "Impostos" do relatório.
5. **Ajustes entre contas**: mesmo nº de lançamento com débito numa conta e crédito de mesmo valor noutra, fora do relatório (ex.: "AJUSTE LANÇAMENTO CONTA INDEVIDA"). Lido de dois jeitos: **move recolhimento** (o crédito tira o recolhimento da conta errada e o débito o aplica na certa) ou **move retenção** (o débito quita, na conta errada, uma retenção lançada antes, citada no histórico ou pareada com ele, e o crédito a lança na conta certa). Ajuste de retenção vale, na conciliação, na data da retenção original, para parear com o recolhimento feito antes do ajuste.
6. **Reclassificações pendentes**: cada recolhimento na conta errada deixa o valor "estacionado" nela, com destino na conta certa. Os ajustes, em ordem cronológica, levam primeiro o que está estacionado com destino à sua conta; um ajuste que leva tudo o que está estacionado numa conta (em bloco) carrega também os outros destinos, que seguem estacionados na nova conta. O que sobra estacionado é a reclassificação pendente (com o lançamento sugerido e os recolhimentos que nenhum ajuste cita pelo nº); o que um ajuste leva além disso é ajuste de outra natureza e fica nas contas.
7. **Um recolhimento, duas retenções**: depois do pareamento 1:1, um débito sem par quita o primeiro par de créditos sem par, lançados antes dele (até 45 dias), que somam exatamente o seu valor (ex.: INSS Terceiros 554,40 = 2 × 277,20). Só nesta aba.
8. **Situação corrigida**: cada conta é conciliada de novo como se as reclassificações estivessem feitas (recolhimentos e pares na conta certa, sem a parte dos ajustes que só desfaz trocas). Mostra o saldo anterior × débitos sem crédito anterior (uma diferença igual a ajuste de outra natureza na conta é dada como coberta) e as retenções a recolher.
9. **Conclusões** em texto, na tela e no XLSX.

Tela e XLSX `Conciliacao_Pagamentos_x_Razao_<exercício>.xlsx` enxutos, com três partes:

- **Reclassificações a fazer**: um caso por linha, com o que está errado à esquerda (lançamento, data, credor, valor e conta onde está) e a correção a lançar à direita (D conta / C conta, valor). Um recolhimento ainda na conta errada é uma correção. Um par na conta errada é um caso só, com duas correções: a da retenção e a do recolhimento. Contas com nome curto, ex.: "COSIRF agregado (.003)".
- **Situação das contas**: cada conta depois das reclassificações (saldo anterior, saldo não recolhido, débitos sem crédito, saldo a recolher, fecha ou não).
- **Pendências** (só se houver): o que reclassificação não resolve (pagamento sem débito, valor diferente, débito sem pagamento, guia com soma diferente, rodapé diferente, conta que não fecha).

O resto da conferência (conclusões, resumo, ajustes já lançados, avisos, divergências) fica na tela em "Detalhes da conferência", fechado.

Endereços antigos (`app.html#app=debcred` e `#app=cosirf`) abrem a Conciliação de Impostos na aba correspondente.

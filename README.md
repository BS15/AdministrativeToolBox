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
- `conciliacao-debito-credito.html` - entrada standalone de Conciliação Débito × Crédito
- `conciliacao-cosirf.html` - entrada standalone de Impostos Federais (COSIRF)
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
| Conciliação Débito × Crédito | Razão (`.csv`) | Lançamentos sem par na tela + XLSX com pares e pendências |
| Impostos Federais (COSIRF) | Razões (`.csv`) das 5 contas COSIRF | Lançamentos sem par por conta na tela + XLSX único |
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

## Conciliação Débito × Crédito

Confere, no razão de uma conta (ex.: INSS a recolher), se cada débito tem um, e só um, crédito de mesmo valor, e vice-versa (relação biunívoca). Entrada: o mesmo razão em CSV da Conciliação de Pagamentos (colunas Data, Histórico, Número do Lançamento, Registro Contábil, Débito, Crédito).

- O casamento é por valor exato, dentro de cada conta do relatório. Cada débito (baixa) quita o crédito de mesmo valor mais antigo ainda em aberto, desde que lançado em **data anterior** à do débito (data, depois nº do lançamento). Débitos sem crédito anterior ficam sem par (em geral quitam o saldo anterior, no início do período); créditos não quitados ficam sem par (em geral ainda a recolher, no fim do período).
- Lista os lançamentos **sem par** com data, nº do lançamento, registro contábil, débito/crédito, valor e histórico, um por linha.
- Confere a soma lida com a linha "Totais" do relatório e mostra o saldo anterior, que explica débitos sem crédito no início do período (provisões do exercício anterior).
- Os pares encontrados ficam numa lista recolhida na tela e na aba "Pares" do XLSX.

## Pix Copia e Cola -> Excel

Lê vários PDFs de solicitação de pagamento no modelo do PagTesouro ("Aguardando realização do pagamento", com "Pix Copia e Cola") e gera uma planilha `.xlsx` única, uma linha por código. A planilha tem uma aba só (**Pix**), com as colunas Arquivo, Pix Copia e Cola, Valor, Número de referência e Validade do QR Code, nessa ordem; situação, observações e referências repetidas ficam na tela.

- **Código Pix Copia e Cola**: lido campo a campo no padrão BR Code (EMV) a partir de `000201` até o campo `63` e conferido pelo CRC16. Funciona mesmo se o código quebrar de linha no PDF.
- **Número de referência**: linha após "Número de referência" (ou `numeroReferencia=` da URL no rodapé).
- **Valor**: linha após "Valor total do serviço" (ou campo 54 do código, se houver).
- Também traz descrição, contribuinte, CNPJ e validade do QR Code.
- Aponta como **ATENÇÃO**: CRC inválido, leitura ambígua do código, referência ou valor não encontrado e duplicidades.
- **Verificação de nº de referência repetido**: compara as referências de todos os PDFs (só os dígitos, sem zeros à esquerda), inclusive páginas do mesmo PDF. Aparece na tela, num quadro próprio e na coluna "Ref. repetida" da tabela. Indica se os códigos Pix do grupo são iguais ou diferentes (diferentes = pagar só um). O mesmo código Pix com referência diferente também é apontado.
- Resultado determinístico: as linhas saem sempre na ordem natural do nome do arquivo ("(2)" antes de "(10)"), seja qual for a ordem de seleção, e a planilha não depende de data, hora, fuso ou idioma do navegador (só o nome do arquivo baixado leva a data). A validade do QR Code vai em coluna própria e não muda a situação da linha. PDF ilegível ou sem código aparece como **FALHA**.
- Na tela, cada código tem botão **Copiar**.

## Envio a Receita (reinf-sender)

O envio dos XMLs da EFD-Reinf a Receita precisa de certificado A1 e conexao mTLS, o que o navegador nao faz. Para isso existe a ferramenta de linha de comando em `reinf-sender/` (Python 3.11+); ver [reinf-sender/README.md](reinf-sender/README.md). As paginas HTML continuam funcionando sem Python.

## Como usar

1. Abra a pasta do projeto.
2. Escolha uma das entradas abaixo:
	- `app.html` para abrir todas as ferramentas no launcher principal.
	- `payments-report-extraction.html` para abrir somente Extração de Pagamentos.
	- `efd-reinf.html` para abrir somente EFD-Reinf.
	- `diarias.html` para abrir somente Diarias.
	- `boleto-extraction.html` para abrir somente Extração de Boletos.
	- `conciliacao-pagamentos.html` para abrir somente Conciliação de Pagamentos.
	- `pix-copia-e-cola.html` para abrir somente Pix Copia e Cola.
	- `conciliacao-debito-credito.html` para abrir somente Conciliação Débito × Crédito.
3. Use a ferramenta e baixe o arquivo gerado.

As entradas standalone carregam o `app.html` com a ferramenta correspondente ja selecionada em modo dedicado.

Sem Python, sem instalacao e sem terminal.

## Estrutura de arquivos

- Os arquivos HTML de entrada ficam na raiz do projeto.
- Apenas a pasta `vendor/js/` precisa acompanhar a distribuicao para funcionamento offline.
- Nao ha dependencia de servidor local, build ou instalacao de pacotes.

## Distribuicao

Para distribuir a aplicacao, envie:

- `app.html`
- `payments-report-extraction.html`
- `efd-reinf.html`
- `diarias.html`
- `boleto-extraction.html`
- `conciliacao-pagamentos.html`
- `pix-copia-e-cola.html`
- pasta `vendor/js/`

Nao e necessario distribuir pasta `apps/`.

## Manual EFD-Reinf

- Consulte o manual completo em `MANUAL_EFD_REINF.md`.
## Impostos Federais (COSIRF)

Recebe os razões (`.csv`, mesmo formato da Conciliação Débito × Crédito) das 5 contas de retenções federais, um arquivo por conta:

- COSIRF - IRRF A RECOLHER
- COSIRF - CSLL A RECOLHER
- COSIRF - COFINS A RECOLHER
- COSIRF - PIS A RECOLHER
- COSIRF - IRRF/COFINS/CSLL/PIS A RECOLHER (agregado)

Em cada conta, separadamente, casa cada débito com um, e só um, crédito de mesmo valor lançado antes dele, o mais antigo em aberto primeiro (mesma regra da Conciliação Débito × Crédito). Mostra um resumo das 5 contas (quantidades, somas, conferência com a linha "Totais" e saldo anterior) e a lista única dos lançamentos sem par, com a conta de cada um. Confere também, por conta, se os débitos sem crédito anterior no período somam o **saldo anterior** (recolhimentos de retenções de exercícios anteriores) e destaca a diferença. O XLSX tem as abas Resumo, Saldo anterior, Sem par e Pares. Pode rodar com menos de 5 arquivos; a mesma conta em dois arquivos dá erro.

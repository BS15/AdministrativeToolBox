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
- pasta `vendor/js/`

Nao e necessario distribuir pasta `apps/`.

## Manual EFD-Reinf

- Consulte o manual completo em `MANUAL_EFD_REINF.md`.
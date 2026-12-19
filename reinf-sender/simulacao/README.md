# Simulação: planilhas fictícias e teste de ponta a ponta

Tudo nesta pasta é **fictício**: contribuinte `11.222.333/0001-81` (CNPJ de exemplo), fornecedores `90.000.00X/0001-XX`, beneficiários com CPF `900.000.0XX-XX` e CPF de contato `111.444.777-35`. Os documentos têm dígitos verificadores válidos para passar nas validações, mas não correspondem a ninguém real.

| Arquivo | Leiaute | O que o gerador faz hoje |
| --- | --- | --- |
| `planilha-ficticia-federais-pj.xlsx` | Federais PJ (R-4020): CNPJ, Abreviatura, Data pagto, Natureza rendimento, Cód. Receita, Valor tributável, Retenção agregada, Retenção individual | R-1000, 3 × R-4020 (agregada em `vlrAgreg`, individual em `vlrIR`) e R-4099 |
| `planilha-ficticia-inss.xlsx` | INSS (R-2010): CNPJ, Abreviatura, Série NF, Número NF, Data NF, Valor bruto NF, Valor retenção NF | R-1000, 3 × R-2010 e R-2099 (tipo de serviço do campo "Tipo de serviço padrão") |
| `planilha-ficticia-retencoes-pf.xlsx` | Retenções PF (R-4010): CPF, Abreviatura, Data pagto, Tipo de reembolso, Valor isento | R-1000, 3 × R-4010 (isentos: diária, ajuda de custo, outros) e R-4099 |
| `planilha-ficticia-modelo-gerador.xlsx` | Modelo do próprio gerador (`template_efd_reinf.xlsx`) | R-1000, R-2010, R-2099, R-4020 e R-4099 |

## Demonstração manual

1. Abra `efd-reinf.html`, escolha uma planilha acima e preencha: CNPJ `11222333000181`, razão social `CONSELHO FICTICIO DE TESTE`, CPF de contato `11144477735`, ambiente **2 - Produção Restrita**, classificação 85, mês 11, ano 2026, tipo de serviço padrão `100000001` (planilha INSS) e natureza PF `10002` (planilha PF). Gere o ZIP.
2. Abra o `reinf-sender.exe`, escolha **Simulação**, clique em **Usar certificado de teste** e siga: Testar conexão, Validar, Enviar, Consultar.

## Teste automático

`teste_ponta_a_ponta.py` faz o mesmo sem intervenção: roda o gerador num Chromium sem janela, compara os valores da planilha com os dos XMLs, envia cada etapa à Receita simulada e consulta os recibos. Cenários: cada planilha sozinha; um mês com três planilhas do mesmo contribuinte (fechamento só na última); e a correção de um período já fechado (reabertura, retificação, novo fechamento). Instruções no início do arquivo.

## O que o teste encontrou e o que foi corrigido (19/12/2026)

Todos os cenários terminam com os eventos aceitos pela Receita simulada.

| # | Problema | Correção |
| --- | --- | --- |
| 1 | R-1000 com `iniValid` no mês corrente: eventos de meses anteriores ficavam sem R-1000 vigente | `iniValid` = período apurado |
| 2 | R-4099 com `fechRet=1` (reabertura) | `fechRet=0`; reabertura virou opção própria |
| 3 | R-2099 sem 6 dos 7 indicadores (falhava no XSD) | os 7 indicadores |
| 4 | "Retenção agregada" não chegava a nenhum XML | vai para `vlrAgreg`/`vlrBaseAgreg`; "Retenção individual" para `vlrIR`/`vlrBaseIR` (decisão do Gui) |
| 5 | Leiaute INSS não reconhecido e sem `tpServico` | apelidos das colunas + campo "Tipo de serviço padrão" |
| 6 | Leiaute PF não reconhecido e sem R-4010 | leitura por CPF e gerador de R-4010 com rendimento isento (`tpIsencao` pelo tipo de reembolso) |
| 7 | `nrInsc` de 14 dígitos em `ideContri` | raiz de 8 dígitos por padrão; 14 só por opção (Adm. Pública Direta Federal). `id` do evento completa com zeros à direita, como manda o Manual do Desenvolvedor (gerador e reinf-sender) |
| 8 | Todo ZIP trazia R-1000 de inclusão | opção "Incluir R-1000" no gerador; o reinf-sender pula R-1000 já aceito |
| 9 | Sem retificação nem reabertura | gerador faz o ZIP de reabertura; o reinf-sender envia como retificação (opção Retificar) o evento que já tem recibo para o mesmo beneficiário e período, e sem a opção explica o que fazer |
| 10 | Sender avançava para os fechamentos com periódicos rejeitados | fechamentos recusados nesse caso, salvo a opção "Fechar mesmo com rejeições" |

Fica a conferir com o certificado real, na produção restrita: as regras da Receita que a simulação não reproduz, e se a natureza jurídica do Conselho exige mesmo a raiz de 8 dígitos (o padrão agora).

# Simulação: planilhas fictícias e teste de ponta a ponta

Tudo nesta pasta é **fictício**: contribuinte `11.222.333/0001-81` (CNPJ de exemplo), fornecedores `90.000.00X/0001-XX`, beneficiários com CPF `900.000.0XX-XX` e CPF de contato `111.444.777-35`. Os documentos têm dígitos verificadores válidos para passar nas validações, mas não correspondem a ninguém real.

| Arquivo | Leiaute | O que o gerador faz hoje |
| --- | --- | --- |
| `planilha-ficticia-federais-pj.xlsx` | Federais PJ (R-4020): CNPJ, Abreviatura, Data pagto, Natureza rendimento, Cód. Receita, Valor tributável, Retenção agregada, Retenção individual | Gera R-1000, 3 × R-4020 e R-4099 |
| `planilha-ficticia-inss.xlsx` | INSS (R-2010): CNPJ, Abreviatura, Série NF, Número NF, Data NF, Valor bruto NF, Valor retenção NF | Recusa: cabeçalho não reconhecido |
| `planilha-ficticia-retencoes-pf.xlsx` | Retenções PF (R-4010): CPF, Abreviatura, Data pagto, Tipo de reembolso, Valor isento | Recusa: cabeçalho não reconhecido, e não há gerador de R-4010 |
| `planilha-ficticia-modelo-gerador.xlsx` | Modelo do próprio gerador (`template_efd_reinf.xlsx`) | Gera R-1000, R-2010, R-2099, R-4020 e R-4099 |

## Demonstração manual

1. Abra `efd-reinf.html`, escolha uma planilha acima e preencha: CNPJ `11222333000181`, razão social `CONSELHO FICTICIO DE TESTE`, CPF de contato `11144477735`, ambiente **2 - Produção Restrita**, classificação 85, mês 11, ano 2026. Gere o ZIP.
2. Abra o `reinf-sender.exe`, escolha **Simulação**, clique em **Usar certificado de teste** e siga: Testar conexão, Validar, Enviar, Consultar.

## Teste automático

`teste_ponta_a_ponta.py` faz o mesmo sem intervenção, para as quatro planilhas: roda o gerador num Chromium sem janela, compara os valores da planilha com os dos XMLs, envia cada etapa à Receita simulada e consulta os recibos. Depois gera e reenvia a mesma planilha, como alguém que corrige e manda de novo. Instruções no início do arquivo.

## O que o teste encontrou (19/12/2026)

Corrigido no gerador (`app.html`) junto com o modo simulação:

1. **R-1000 com `iniValid` no mês corrente.** Gerando em dezembro os eventos de novembro, o R-1000 só valia a partir de dezembro e a Receita rejeitaria todos os R-4020 e o R-4099 ("contribuinte sem R-1000 vigente"). Agora `iniValid` é o período apurado.
2. **R-4099 com `fechRet=1`.** 1 é reabertura; fechamento é 0.
3. **R-2099 sem 6 dos 7 indicadores de `infoFech`.** O evento falhava no XSD. Agora vai `evtServTm=S` e os demais `N`.

Ainda abertos (precisam de decisão ou de mais trabalho):

4. **"Retenção agregada" se perde.** Na planilha Federais PJ, R$ 1.250,10 de retenção agregada não chegam a nenhum XML: só "Retenção individual" vira `vlrIR`; não sai `vlrAgreg`/`vlrBaseAgreg`. Falta definir o que cada coluna significa.
5. **Leiaute INSS não é reconhecido** ("Data NF", "Valor bruto NF", "Valor retenção NF" sem apelido) e o R-2010 exige `tpServico`, que a planilha não tem.
6. **Leiaute Retenções PF não é reconhecido** e não existe gerador de R-4010.
7. **`nrInsc` com 14 dígitos em `ideContri`.** Só órgão da Administração Pública Direta Federal usa 14; um conselho (autarquia) usa a raiz de 8. A simulação mostra isso como aviso; a Receita recusaria. Confirmar a natureza jurídica antes de mudar.
8. **Todo ZIP traz um R-1000 de inclusão.** No segundo mês a Receita rejeita ("já existe R-1000"). O gerador precisa de uma opção para não incluir o R-1000.
9. **Não há retificação nem reabertura.** Reenviar uma planilha corrigida gera eventos novos com `indRetif=1`: são rejeitados como repetidos e, depois do R-4099, como período fechado. Falta gerar `indRetif=2` com o recibo original (o registro do reinf-sender tem os recibos) e o R-4099 de reabertura.
10. **O reinf-sender avança de etapa mesmo com rejeições.** Se os R-4020 forem rejeitados, o envio seguinte manda o R-4099 e fecha um período incompleto; hoje há só um aviso. Sugestão: recusar a etapa de fechamentos enquanto houver rejeição na etapa anterior do mesmo arquivo, salvo confirmação.

# reinf-sender

Envia eventos da EFD-Reinf à Receita Federal: assina cada XML com o certificado A1, monta lotes de até 50 eventos, transmite pelo webservice assíncrono e guarda protocolos e recibos num arquivo SQLite local.

Distribuído como um único `reinf-sender.exe`: duplo clique abre a interface no navegador, sem instalar nada. Também funciona por linha de comando. As páginas HTML do AdministrativeToolBox não fazem o envio porque a Receita exige conexão HTTPS com certificado do cliente (mTLS), que uma página web não pode apresentar.

Para a avaliação da TI (rede, arquivos, certificado, build): [SEGURANCA.md](SEGURANCA.md).

## Como funciona a conexão

- Só há conexão de **saída**: o programa chama a Receita pela internet (HTTPS, porta 443). Não precisa de servidor, IP fixo, domínio nem porta aberta. Roda num computador comum do escritório.
- O certificado ICP-Brasil **A1** (.pfx + senha) faz duas coisas: autentica a conexão e assina cada evento.
- Serve o e-CNPJ do órgão, o e-CPF do representante legal ou o certificado de um procurador com procuração eletrônica para a EFD-Reinf no e-CAC.
- Endereços: `pre-reinf.receita.economia.gov.br` (produção restrita, testes) e `reinf.receita.economia.gov.br` (produção). Um firewall corporativo precisa liberar os dois.

## Obter o executável

O `.exe` é gerado pelo GitHub Actions (workflow `reinf-sender`) a cada alteração nesta pasta: abra a execução mais recente, baixe o artefato `reinf-sender-windows` e confira o SHA-256 (ver [SEGURANCA.md](SEGURANCA.md)). Numa tag `reinf-sender-vX.Y.Z` ele também sai como release.

## Uso pela interface

1. Gere o ZIP de XMLs no `efd-reinf.html`, como hoje.
2. Dê duplo clique em `reinf-sender.exe`. Abre uma janela preta (feche-a para encerrar) e o navegador com a interface.
3. Carregue o certificado A1 (.pfx) e digite a senha.
4. Escolha o ambiente (produção restrita para testes) e clique em **Testar conexão**.
5. Escolha o ZIP e clique em **Validar e conferir valores**. Aparece a **Conferência de valores**: uma tabela por
   tipo de evento (R-2010, R-4020, R-4010) com cada beneficiário, o período, o valor bruto, as bases e as retenções,
   e a linha de total do período. Pontos suspeitos ficam marcados (retenção maior que a base, base maior que o bruto,
   total do R-2010 diferente da soma das notas, INSS fora de 11% ou 3,5%, isento maior que o bruto).
6. Compare com a planilha de controle e marque **Conferi os valores com a planilha de controle**. Só então o botão
   **Enviar à Receita** libera. Trocar o ZIP, uma opção ou o ambiente exige validar de novo. Etapas sem valores
   (R-1000, fechamentos) liberam depois de validar.
7. Depois do envio a página consulta sozinha (a cada minuto; na simulação, a cada 4 s) e, quando a Receita termina,
   abre o **comprovante** logo abaixo: contribuinte, lote, protocolo, recibo de cada evento com os valores e os
   totais dos eventos aceitos. **Imprimir / salvar em PDF** usa o diálogo de impressão do navegador. Nada novo é
   instalado nem gravado, e não abre outra janela. O comprovante de qualquer lote fica no botão **Comprovante** da
   lista. Se a Receita demorar mais de 20 minutos, use **Consultar lotes em processamento** depois.

Pela linha de comando, `validar` imprime a mesma conferência (valores por beneficiário e totais do período).

## Modo simulação (sem certificado e sem internet)

Para testar o fluxo inteiro ou demonstrá-lo antes de ter o certificado ICP-Brasil. **Nada é enviado à Receita**: os lotes vão para uma Receita simulada dentro do próprio programa, sem conexão de rede.

1. Na interface, escolha **Simulação** no passo 2 (a tela fica roxa) e clique em **Usar certificado de teste**.
2. Gere o ZIP no `efd-reinf.html` com uma das planilhas fictícias de [`simulacao/`](simulacao/) (produção restrita, `tpAmb=2`).
3. Siga como no uso normal: Validar, Enviar, Consultar. Em alguns segundos aparecem recibos fictícios (`N-99-9999-AAMM-N`) ou ocorrências.

A Receita simulada confere a assinatura de cada evento, os XSDs, `tpAmb`, o contribuinte, R-1000 vigente no período, evento repetido, período já fechado, `fechRet` do R-4099 e `dtFG` fora do período. Ocorrências dela começam com `SIM-`. As demais regras da Receita (centenas) e o aceite do certificado real só a produção restrita prova.

Pela linha de comando, acrescente `--simulacao`:

```
reinf-sender gerar-certificado-teste --saida teste.pfx      (senha: simulacao)
reinf-sender enviar    efd_reinf.zip --certificado teste.pfx --simulacao
reinf-sender consultar               --certificado teste.pfx --simulacao
reinf-sender listar --simulacao
```

Os lotes simulados ficam em `reinf-simulacao.sqlite3`, separados do registro real. Para recomeçar do zero, apague esse arquivo e `reinf-simulacao-receita.json` na mesma pasta. O teste de ponta a ponta (planilha → gerador → envio simulado) está em [`simulacao/teste_ponta_a_ponta.py`](simulacao/teste_ponta_a_ponta.py).

## Uso pela linha de comando

```
reinf-sender certificado    --certificado C:\certificados\orgao.pfx
reinf-sender testar-conexao --certificado C:\certificados\orgao.pfx
reinf-sender validar  efd_reinf.zip --certificado C:\certificados\orgao.pfx
reinf-sender enviar   efd_reinf.zip --certificado C:\certificados\orgao.pfx
reinf-sender consultar              --certificado C:\certificados\orgao.pfx
reinf-sender listar
reinf-sender listar --lote 1
```

Sem o `.exe`, com Python 3.11+: `py -m pip install -r requirements.txt` e `py -m reinf_sender ...` na pasta `reinf-sender`.

- A senha do certificado é pedida no terminal e não é gravada. Para não digitar, defina `REINF_CERT_SENHA` na sessão. `REINF_CERT_PATH` substitui `--certificado`.
- `testar-conexao` faz só uma consulta de leitura (recibos do R-1000). Qualquer resposta HTTP prova que o certificado foi aceito. Com e-CPF, informe o CNPJ do órgão com `--nr-insc` (na interface, no campo acima de **Testar conexão**).
- `validar` assina e confere cada evento no XSD oficial, sem enviar nada.
- `enviar` manda uma etapa por vez: primeiro tabelas (R-1000), depois os eventos do período (R-4020, R-2010...), por fim os fechamentos (R-4099, R-2099). Depois que a etapa anterior for aceita, repita o comando com o mesmo ZIP: os eventos já registrados são ignorados e segue a próxima etapa. Enquanto um evento de etapa anterior estiver pendente (sem consulta), o envio da etapa seguinte é recusado. `--tudo` manda todas as etapas de uma vez.
- Um R-1000 de inclusão já aceito antes não é reenviado. Um evento periódico que já tem recibo para o mesmo beneficiário e período é recusado; com `--retificar` ele vai como retificação (`indRetif=2` com o recibo original). Se o período já foi fechado, envie antes o ZIP de reabertura gerado no `efd-reinf.html`.
- Os fechamentos (R-2099/R-4099) são recusados enquanto houver evento periódico rejeitado no mesmo arquivo, para não fechar um período incompleto. `--fechar-mesmo-com-rejeicoes` passa por cima.
- O ambiente padrão é **2, produção restrita**. Para produção: `--ambiente 1 --confirmar-producao`, e os XMLs precisam ter sido gerados com `tpAmb=1`. Evento com `tpAmb` diferente do ambiente é recusado.
- `consultar` busca o resultado dos lotes em processamento e mostra recibo ou ocorrências de cada evento, com o arquivo de origem.

## Registro local

`%LOCALAPPDATA%\reinf-sender\reinf-registro.sqlite3` (ou `--registro` / `REINF_PASTA_DADOS`) guarda o XML assinado de cada evento, o protocolo do lote, o recibo e as ocorrências. O recibo é necessário para retificar (`indRetif=2`) ou excluir (R-9000) um evento depois. Faça cópia de segurança desse arquivo. Um evento já registrado não é reenviado.

## Segurança

- Guarde o `.pfx` fora desta pasta e nunca o envie ao repositório (`.gitignore` já bloqueia `*.pfx`, `*.p12` e o registro).
- O certificado e a senha ficam só na memória; a chave nunca é gravada em claro. Detalhes em [SEGURANCA.md](SEGURANCA.md).

## Se a conexão falhar

| Mensagem | O que fazer |
| --- | --- |
| Falha TLS / confiança no servidor | Salve a cadeia ICP-Brasil em PEM e aponte `REINF_CA_BUNDLE` para ela |
| HTTP 495/496 | Certificado vencido, revogado ou não aceito pela Receita |
| HTTP 429 | Muitas requisições seguidas; espere alguns minutos |
| HTTP 500/503 | Indisponibilidade da Receita; tente mais tarde (o lote fica registrado como falha de comunicação) |

## Desenvolvimento

```
py -m pip install -r requirements-dev.txt
py -m pytest
ruff check .
bandit -r reinf_sender -ll
```

Os testes geram um certificado autoassinado, assinam eventos, conferem a assinatura com um verificador independente (`signxml`) e validam tudo nos XSDs oficiais de `reinf_sender/schemas`.

Referências: Manual de Orientação ao Desenvolvedor EFD-Reinf v2.8 (ago/2026) e leiautes v2.1.2.

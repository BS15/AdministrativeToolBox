# reinf-sender

Envia eventos da EFD-Reinf à Receita Federal: assina cada XML com o certificado A1, monta lotes de até 50 eventos, transmite pelo webservice assíncrono e guarda protocolos e recibos num arquivo SQLite local.

Ferramenta de linha de comando em Python, separada das páginas HTML do AdministrativeToolBox. O navegador não consegue fazer o envio: a Receita exige conexão HTTPS com certificado do cliente (mTLS), que uma página web não pode apresentar.

## Como funciona a conexão

- Só há conexão de **saída**: o programa chama a Receita pela internet (HTTPS, porta 443). Não precisa de servidor, IP fixo, domínio nem porta aberta. Roda num computador comum do escritório.
- O certificado ICP-Brasil **A1** (.pfx + senha) faz duas coisas: autentica a conexão e assina cada evento.
- Serve o e-CNPJ do órgão, o e-CPF do representante legal ou o certificado de um procurador com procuração eletrônica para a EFD-Reinf no e-CAC.
- Endereços: `pre-reinf.receita.economia.gov.br` (produção restrita, testes) e `reinf.receita.economia.gov.br` (produção). Um firewall corporativo precisa liberar os dois.

## Instalação (Windows)

1. Instale o Python 3.11 ou mais novo em python.org (marque "Add python.exe to PATH").
2. Abra o Prompt de Comando na pasta `reinf-sender` e rode:

```
py -m pip install -r requirements.txt
```

## Uso

O fluxo do mês é: gerar o ZIP no `efd-reinf.html`, validar, enviar, consultar.

```
py -m reinf_sender certificado    --certificado C:\certificados\orgao.pfx
py -m reinf_sender testar-conexao --certificado C:\certificados\orgao.pfx
py -m reinf_sender validar  efd_reinf.zip --certificado C:\certificados\orgao.pfx
py -m reinf_sender enviar   efd_reinf.zip --certificado C:\certificados\orgao.pfx
py -m reinf_sender consultar              --certificado C:\certificados\orgao.pfx
py -m reinf_sender listar
py -m reinf_sender listar --lote 1
```

- A senha do certificado é pedida no terminal e não é gravada. Para não digitar, defina `REINF_CERT_SENHA` na sessão. `REINF_CERT_PATH` substitui `--certificado`.
- `testar-conexao` faz só uma consulta de leitura (recibos do R-1000). Qualquer resposta HTTP prova que o certificado foi aceito.
- `validar` assina e confere cada evento no XSD oficial, sem enviar nada.
- `enviar` manda uma etapa por vez: primeiro tabelas (R-1000), depois os eventos do período (R-4020, R-2010...), por fim os fechamentos (R-4099, R-2099). Repita o comando depois que a etapa anterior for aceita, ou use `--tudo`.
- O ambiente padrão é **2, produção restrita**. Para produção: `--ambiente 1 --confirmar-producao`, e os XMLs precisam ter sido gerados com `tpAmb=1`. Evento com `tpAmb` diferente do ambiente é recusado.
- `consultar` busca o resultado dos lotes em processamento e mostra recibo ou ocorrências de cada evento, com o arquivo de origem.

## Registro local

`reinf-registro.sqlite3` (na pasta onde o comando roda, ou `--registro`) guarda o XML assinado de cada evento, o protocolo do lote, o recibo e as ocorrências. O recibo é necessário para retificar (`indRetif=2`) ou excluir (R-9000) um evento depois. Faça cópia de segurança desse arquivo. Um evento já registrado não é reenviado.

## Segurança

- Guarde o `.pfx` fora desta pasta e nunca o envie ao repositório (`.gitignore` já bloqueia `*.pfx`, `*.p12` e o registro).
- Durante cada chamada HTTPS, o certificado e a chave são gravados em arquivos temporários com permissão restrita e apagados ao final.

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
```

Os testes geram um certificado autoassinado, assinam eventos, conferem a assinatura com um verificador independente (`signxml`) e validam tudo nos XSDs oficiais de `reinf_sender/schemas`.

Referências: Manual de Orientação ao Desenvolvedor EFD-Reinf v2.8 (ago/2026) e leiautes v2.1.2.

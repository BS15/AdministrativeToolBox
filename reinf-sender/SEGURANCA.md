# reinf-sender: ficha de segurança para a TI

Versão 1.1.0. Este documento descreve o que o `reinf-sender.exe` faz, com quem se comunica, o que grava e como foi construído, para avaliação e liberação pela equipe de TI.

## Resumo

| Item | Resposta |
| --- | --- |
| Finalidade | Assinar e transmitir à Receita Federal os eventos da EFD-Reinf (XML) gerados pela planilha do órgão, e guardar os recibos |
| Instalação | Nenhuma. Um único `.exe`; não exige administrador, não cria serviço, não altera registro do Windows, não se atualiza sozinho |
| Rede de saída | Apenas HTTPS (porta 443) para `pre-reinf.receita.economia.gov.br` (testes) e `reinf.receita.economia.gov.br` (produção) |
| Rede de entrada | Nenhuma da rede. Interface atende só em `127.0.0.1`, porta aleatória, enquanto o programa está aberto |
| Telemetria / atualização automática | Não há |
| Dados gravados | `%LOCALAPPDATA%\reinf-sender\reinf-registro.sqlite3` (XMLs enviados, protocolos, recibos). Nenhuma senha ou chave |
| Certificado digital | ICP-Brasil A1 (.pfx) escolhido pelo usuário a cada sessão; fica só na memória do processo |
| Código-fonte | Aberto neste repositório (`reinf-sender/`), Python 3.12 |
| Build | GitHub Actions a partir do código do repositório, dependências fixadas por hash, SHA-256 publicado |

## Comunicação de rede

- O cliente HTTP tem os dois endereços da Receita fixos no código (`reinf_sender/cliente.py`). Qualquer outro destino é recusado antes da conexão, e redirecionamentos não são seguidos.
- TLS 1.2 ou superior, com verificação do certificado do servidor. Autenticação mútua (mTLS) com o certificado A1, exigência da Receita (Manual de Orientação ao Desenvolvedor EFD-Reinf v2.8).
- O certificado de cliente só é anexado às conexões com o host oficial do ambiente escolhido.
- Para liberar em firewall/proxy: saída HTTPS para os dois hosts acima. Se o proxy fizer inspeção TLS, aponte `REINF_CA_BUNDLE` para a cadeia PEM confiável. A autenticação mútua pode não funcionar através de inspeção TLS; nesse caso, libere os dois hosts sem inspeção.

## Interface local

O `.exe` abre uma página no navegador padrão, servida pelo próprio programa:

- escuta somente em `127.0.0.1` (nunca em `0.0.0.0`); outros computadores não conseguem acessar;
- o cabeçalho `Host` é conferido (bloqueia ataques de DNS rebinding);
- entrada por link com token aleatório de 256 bits, mostrado só na janela do programa, trocado por cookie `HttpOnly; SameSite=Strict`; sem o cookie nada é servido;
- toda ação exige POST com cabeçalho próprio e `Origin` igual ao endereço local, o que impede que outro site aberto no navegador acione a API;
- `Content-Security-Policy` restritiva (nenhum script externo ou inline, nenhum frame), `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`;
- textos vindos de arquivos ou da Receita são exibidos como texto, nunca interpretados como HTML;
- tamanho máximo de requisição de 40 MB; arquivos estáticos servidos de uma lista fixa.

## Certificado digital e senha

- O usuário escolhe o `.pfx` e digita a senha a cada sessão. Nenhum dos dois é gravado em disco, em log ou no registro.
- O certificado fica só na memória e é descartado ao clicar em "Esquecer certificado", após 30 minutos sem uso, ou ao fechar o programa.
- O módulo TLS do Python só lê a chave de arquivo. Por isso a chave é gravada por alguns milissegundos na pasta temporária do usuário, **cifrada** com uma senha aleatória que existe só na memória, e apagada logo após a leitura. A chave nunca toca o disco em claro.
- Modo linha de comando: a senha é pedida no terminal sem eco, ou lida da variável `REINF_CERT_SENHA` se o usuário a definir.

## Arquivos e entradas

- Leitura de XML com entidades externas e acesso à rede desligados (proteção contra XXE).
- ZIPs de entrada com limites de quantidade de arquivos, tamanho por arquivo e tamanho total descompactado (proteção contra "zip bomb").
- Cada evento é validado contra os esquemas XSD oficiais da Receita, embutidos no programa, antes de qualquer envio.
- O registro SQLite guarda os XMLs assinados e as respostas da Receita. Contém dados fiscais do órgão e de fornecedores (CNPJ, valores), não contém segredos. Inclua a pasta em backup e restrinja o acesso como qualquer documento fiscal.
- Em tempo de execução, o `.exe` (PyInstaller, arquivo único) se descompacta em `%TEMP%\_MEIxxxxxx` e apaga essa pasta ao fechar.

## Proteções contra erro operacional

- Ambiente padrão é produção restrita (testes). Produção exige escolha explícita e digitar `PRODUCAO` na confirmação.
- Evento cujo `tpAmb` não corresponde ao ambiente escolhido é recusado.
- Um evento já registrado (mesmo `id`) nunca é reenviado.
- Envio por etapas (tabelas, eventos do período, fechamentos), para não fechar o período antes de os eventos serem aceitos.

## Cadeia de construção (supply chain)

- O `.exe` é gerado pelo workflow `.github/workflows/reinf-sender.yml` em `windows-latest`, a partir do commit do repositório. O log do build fica no GitHub Actions.
- Dependências instaladas com `pip --require-hashes` a partir de `empacotar/requirements-build.lock`: cada pacote tem versão e hash SHA-256 fixos.
- Ações do GitHub fixadas por hash de commit.
- A cada alteração, o workflow roda: testes em Windows e Linux, `pip-audit` (vulnerabilidades conhecidas nas dependências), `bandit` e `ruff` com regras de segurança (análise estática), e um teste do próprio `.exe` com certificado de teste.
- O SHA-256 do `.exe` é publicado junto com o arquivo e no resumo do build.

### Conferir o executável

```
Get-FileHash .\reinf-sender.exe -Algorithm SHA256
```

O resultado deve ser igual ao conteúdo de `reinf-sender.exe.sha256` e ao SHA-256 mostrado no resumo do build.

### Gerar o executável a partir do código (opcional)

```
cd reinf-sender
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install --require-hashes --no-deps -r empacotar\requirements-build.lock
.venv\Scripts\python -m PyInstaller --clean --noconfirm empacotar\reinf-sender.spec
```

## Recomendações para a TI

1. **Assinar o `.exe`** com o certificado de assinatura de código do órgão, se houver (`signtool sign /fd SHA256 /tr <servidor de carimbo de tempo> /td SHA256 reinf-sender.exe`). Executáveis gerados com PyInstaller sem assinatura podem disparar o SmartScreen ou falsos positivos de antivírus.
2. Liberar saída HTTPS apenas para os dois hosts da Receita.
3. Guardar o `.pfx` em pasta acessível só ao usuário responsável; o programa não precisa de acesso a ele fora da sessão.
4. Usar com conta de usuário comum (sem administrador).
5. Fazer backup de `%LOCALAPPDATA%\reinf-sender\`: os recibos são necessários para retificar ou excluir eventos depois.

## Riscos residuais

- Enquanto o certificado está carregado, quem tiver acesso à sessão Windows do usuário pode usar a interface. Feche o programa ou clique em "Esquecer certificado" ao terminar, e bloqueie a tela ao se ausentar.
- O link de entrada aparece na janela do programa; não o compartilhe.
- O registro SQLite não é cifrado (não contém segredos, mas contém dados fiscais).

## Componentes de terceiros

| Componente | Uso | Licença |
| --- | --- | --- |
| lxml | Leitura de XML e validação XSD | BSD |
| cryptography | Certificado A1 e assinatura RSA-SHA256 | Apache 2.0 / BSD |
| requests, urllib3, idna, charset-normalizer, certifi | Cliente HTTPS | Apache 2.0, MIT, BSD, MIT, MPL 2.0 |
| cffi, pycparser | Dependências do cryptography | MIT, BSD |
| PyInstaller | Empacotamento (só no build) | GPL 2.0 com exceção para o bootloader, que permite distribuir o executável |

Versões exatas e hashes: `empacotar/requirements-build.lock`.

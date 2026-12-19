# reinf-sender: ficha de segurança para a TI

Versão 1.2.0. Este documento descreve o que o `reinf-sender.exe` faz, com quem se comunica, o que grava e como foi construído, para avaliação e liberação pela equipe de TI.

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
| Build | GitHub Actions a partir do código do repositório, dependências do executável fixadas por hash, SHA-256 e atestação de proveniência (Sigstore) publicados |

## Comunicação de rede

- O cliente HTTP tem os dois endereços da Receita fixos no código (`reinf_sender/cliente.py`). Qualquer outro destino é recusado antes da conexão, e redirecionamentos não são seguidos.
- TLS 1.2 ou superior, com verificação do certificado do servidor. Autenticação mútua (mTLS) com o certificado A1, exigência da Receita (Manual de Orientação ao Desenvolvedor EFD-Reinf v2.8).
- O certificado de cliente só é anexado às conexões com o host oficial do ambiente escolhido.
- **Modo simulação** (opcional, para testes e demonstração): o cliente aponta para `https://receita-simulada.reinf-sender.invalid`, um domínio `.invalid` que por norma nunca existe em DNS (RFC 6761), e a sessão HTTP desse modo só tem um adaptador que responde dentro do próprio processo (`reinf_sender/simulador.py`): nenhum socket é aberto e nenhum proxy do sistema é usado. Os testes automatizados conferem isso bloqueando qualquer conexão durante um envio simulado.
- Para liberar em firewall/proxy: saída HTTPS para os dois hosts acima. Se o proxy fizer inspeção TLS, aponte `REINF_CA_BUNDLE` para a cadeia PEM confiável. A autenticação mútua pode não funcionar através de inspeção TLS; nesse caso, libere os dois hosts sem inspeção.

## Interface local

O `.exe` abre uma página no navegador padrão, servida pelo próprio programa:

- escuta somente em `127.0.0.1` (nunca em `0.0.0.0`); outros computadores não conseguem acessar. Outros processos do **mesmo** computador (inclusive de outros usuários, num servidor de terminal) alcançam a porta, mas nada conseguem sem as duas credenciais abaixo;
- a porta é aberta em modo exclusivo (`SO_EXCLUSIVEADDRUSE`), para que outro programa não se ligue a ela e intercepte o navegador;
- o cabeçalho `Host` é conferido (bloqueia ataques de DNS rebinding);
- entrada por link com token aleatório de 256 bits, mostrado na janela do programa e aberto no navegador padrão. O link entrega duas credenciais: um cookie `HttpOnly; SameSite=Strict` e uma chave de API (256 bits) que a página guarda no `sessionStorage` da aba. Sem o cookie nenhuma página é servida;
- toda chamada à API (leitura ou ação) exige a chave de API no cabeçalho `X-Reinf-Sender`. Isso é necessário porque cookies não separam portas (RFC 6265, seção 8.5): um outro programa escutando em `127.0.0.1` numa outra porta poderia receber o cookie, mas não a chave, que fica isolada na origem exata desta interface;
- toda ação exige POST com `Origin` igual ao endereço local, o que impede que outro site aberto no navegador acione a API;
- `Content-Security-Policy` restritiva (nenhum script externo ou inline, nenhum frame), `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`;
- textos vindos de arquivos ou da Receita são exibidos como texto, nunca interpretados como HTML;
- tamanho máximo de requisição de 40 MB; arquivos estáticos servidos de uma lista fixa.

## Certificado digital e senha

- O usuário escolhe o `.pfx` e digita a senha a cada sessão. Nenhum dos dois é gravado em disco, em log ou no registro.
- O certificado fica só na memória e é descartado ao clicar em "Esquecer certificado", após 30 minutos sem uso (conferido a cada 30 segundos, mesmo sem ninguém usar a interface), ou ao fechar o programa. "Descartar" significa soltar a referência: o Python não consegue zerar a memória, então cópias podem permanecer na RAM do processo até serem sobrescritas (ver Riscos residuais).
- O módulo TLS do Python só lê a chave de arquivo. Por isso, a cada conexão, a chave é gravada por alguns milissegundos numa subpasta aleatória da pasta temporária do usuário (`%TEMP%`, protegida pelas permissões do próprio usuário), **cifrada** (PKCS#8 com senha aleatória de 256 bits que existe só na memória), e apagada logo após a leitura. A chave nunca toca o disco em claro.
- Modo simulação: o programa pode gerar um certificado **de teste**, autoassinado, sem valor legal, marcado no titular (`O=reinf-sender SIMULACAO`). Na interface ele é criado só na memória; pela linha de comando (`gerar-certificado-teste`) é gravado onde o usuário pedir. O cliente real (produção restrita ou produção) recusa esse certificado antes de qualquer conexão.
- Modo linha de comando: a senha é pedida no terminal sem eco, ou lida da variável `REINF_CERT_SENHA` se o usuário a definir.

## Arquivos e entradas

- Leitura de XML com entidades externas e acesso à rede desligados (proteção contra XXE).
- ZIPs de entrada com limites de quantidade de arquivos, tamanho por arquivo e tamanho total descompactado (proteção contra "zip bomb").
- Cada evento é validado contra os esquemas XSD oficiais da Receita, embutidos no programa, antes de qualquer envio.
- O registro SQLite guarda os XMLs assinados e as respostas da Receita. Contém dados fiscais do órgão e de fornecedores (CNPJ, valores), não contém segredos. Inclua a pasta em backup e restrinja o acesso como qualquer documento fiscal.
- O ZIP é lido só em memória; nada é extraído para o disco, então nomes de arquivo como `..\..\x.xml` não têm efeito. ZIPs corrompidos, com senha ou com compressão desconhecida são recusados com mensagem clara.
- Em tempo de execução, o `.exe` (PyInstaller, arquivo único) se descompacta em `%TEMP%\_MEIxxxxxx` (bibliotecas do programa, nenhum dado ou segredo) e apaga essa pasta ao fechar normalmente. Se o processo for encerrado à força (Gerenciador de Tarefas, queda de energia), a pasta pode sobrar e pode ser apagada à mão.

## Proteções contra erro operacional

- Ambiente padrão é produção restrita (testes). Produção exige escolha explícita e digitar `PRODUCAO` na confirmação.
- Evento cujo `tpAmb` não corresponde ao ambiente escolhido é recusado.
- Um evento já registrado (mesmo `id`) nunca é reenviado.
- Envio por etapas (tabelas, eventos do período, fechamentos), para não fechar o período antes de os eventos serem aceitos. Os fechamentos são recusados se algum evento periódico do mesmo arquivo foi rejeitado, salvo confirmação explícita.
- Evento que já tem recibo para o mesmo beneficiário e período só é reenviado como retificação, com escolha explícita do operador; R-1000 já aceito não é reenviado.
- Modo simulação: faixa e cabeçalho roxos com o aviso "nada é enviado à Receita Federal", ocorrências com prefixo `SIM-`, recibos fictícios no formato `N-99-9999-AAMM-N` e um registro separado (`reinf-simulacao.sqlite3`), para que um envio simulado nunca se misture aos recibos reais nem impeça o envio real do mesmo evento. A simulação só aceita eventos com `tpAmb=2`.

## Cadeia de construção (supply chain)

- O `.exe` é gerado pelo workflow `.github/workflows/reinf-sender.yml` em `windows-latest`, a partir do commit do repositório. O log do build fica no GitHub Actions.
- Tudo o que entra no `.exe` é instalado com `pip --require-hashes` a partir de `empacotar/requirements-build.lock`: cada pacote tem versão e hash SHA-256 fixos. As ferramentas que só rodam nos testes e nas verificações (`pytest`, `pip-audit`, `bandit`, `ruff`) também são instaladas com hash fixo, de `empacotar/requirements-ci.lock`, nas mesmas versões das bibliotecas do executável; elas não vão para o `.exe`.
- Ações do GitHub fixadas por hash de commit (conferidos contra as tags oficiais).
- A cada alteração, o workflow roda: testes em Windows e Linux, `pip-audit` (vulnerabilidades conhecidas nas dependências do executável), `bandit` (severidade média ou maior) e `ruff` com regras de segurança (análise estática), e um teste do próprio `.exe` com certificado de teste.
- O `pip-audit` roda também toda segunda-feira, mesmo sem alterações, e o workflow falha se surgir vulnerabilidade conhecida numa dependência. O Dependabot abre PRs para atualizar as Actions fixadas por hash.
- A branch `main` e as tags `reinf-sender-v*` são protegidas por regras do repositório: mudanças só entram por PR com os testes passando, e as tags de release não podem ser movidas nem apagadas.
- O SHA-256 do `.exe` é publicado junto com o arquivo e no resumo do build. Ele prova que o arquivo não foi corrompido, mas, por estar no mesmo lugar que o `.exe`, não prova sozinho quem o gerou.
- Por isso o workflow também publica uma **atestação de proveniência** assinada (Sigstore, emitida pelo próprio GitHub Actions), que liga o hash do `.exe` ao repositório, ao workflow e ao commit que o geraram.
- Uma release só é publicada se a tag apontar para um commit que já está na branch `main`.

### Conferir o executável

```
Get-FileHash .\reinf-sender.exe -Algorithm SHA256
```

O resultado deve ser igual ao conteúdo de `reinf-sender.exe.sha256` e ao SHA-256 mostrado no resumo do build.

Para conferir a origem (requer o GitHub CLI):

```
gh attestation verify .\reinf-sender.exe --repo BS15/AdministrativeToolBox
```

A verificação confirma que este arquivo exato foi gerado pelo workflow deste repositório, e mostra o commit.

### Gerar o executável a partir do código (opcional)

O PyInstaller não gera executáveis idênticos byte a byte (há carimbos de data e caminhos), então o SHA-256 de um build local não vai coincidir com o publicado. Use o build local para revisar o código; use a atestação para conferir o arquivo distribuído.

```
cd reinf-sender
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install --require-hashes --no-deps -r empacotar\requirements-build.lock
.venv\Scripts\python -m PyInstaller --clean --noconfirm empacotar\reinf-sender.spec
```

## Recomendações para a TI

1. **Assinar o `.exe`** com o certificado de assinatura de código do órgão, se houver (`signtool sign /fd SHA256 /tr <servidor de carimbo de tempo> /td SHA256 reinf-sender.exe`). Executáveis gerados com PyInstaller sem assinatura podem disparar o SmartScreen ou falsos positivos de antivírus.
2. Liberar saída HTTPS apenas para os dois hosts da Receita.
3. Preferir uma estação de uso individual. Em servidor de terminal (RDS/Citrix) compartilhado, a interface continua protegida pelas credenciais da sessão, mas a área de memória e a pasta temporária ficam na mesma máquina que outros usuários.
4. Guardar o `.pfx` em pasta acessível só ao usuário responsável; o programa não precisa de acesso a ele fora da sessão.
5. Usar com conta de usuário comum (sem administrador).
6. Fazer backup de `%LOCALAPPDATA%\reinf-sender\`: os recibos são necessários para retificar ou excluir eventos depois.

## Riscos residuais

- Enquanto o certificado está carregado, quem tiver acesso à sessão Windows do usuário pode usar a interface. Feche o programa ou clique em "Esquecer certificado" ao terminar, e bloqueie a tela ao se ausentar.
- O link de entrada aparece na janela do programa; não o compartilhe.
- O registro SQLite não é cifrado (não contém segredos, mas contém dados fiscais).
- Chave e senha ficam na memória do processo enquanto o certificado está carregado e podem permanecer nela depois de "esquecidas", até serem sobrescritas. Um administrador da máquina, um despejo de memória (crash dump) ou o arquivo de paginação podem conter essas cópias. Isso vale para qualquer programa que use certificado A1.
- No modo linha de comando, se a senha for passada pela variável `REINF_CERT_SENHA`, ela fica visível para outros programas do mesmo usuário enquanto a variável existir. Prefira digitar a senha quando pedida.
- O `.exe` não tem assinatura de código (Authenticode) enquanto o órgão não assiná-lo (Recomendação 1).

## Componentes de terceiros

| Componente | Uso | Licença |
| --- | --- | --- |
| lxml | Leitura de XML e validação XSD | BSD |
| cryptography | Certificado A1 e assinatura RSA-SHA256 | Apache 2.0 / BSD |
| requests, urllib3, idna, charset-normalizer, certifi | Cliente HTTPS | Apache 2.0, MIT, BSD, MIT, MPL 2.0 |
| cffi, pycparser | Dependências do cryptography | MIT, BSD |
| PyInstaller | Empacotamento (só no build) | GPL 2.0 com exceção para o bootloader, que permite distribuir o executável |

Versões exatas e hashes: `empacotar/requirements-build.lock`.

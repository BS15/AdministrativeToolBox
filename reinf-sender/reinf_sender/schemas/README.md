# Esquemas XSD empacotados

A validação escolhe o XSD pelo namespace da raiz `<Reinf>`. Um evento cujo namespace não está aqui é recusado antes do envio.

| Arquivo | Origem | Observação |
| --- | --- | --- |
| `envioLoteEventosAssincrono-v1_00_00.xsd`, `retornoLoteEventosAssincrono-v1_00_00.xsd` | Pacote de comunicação do lote assíncrono da Receita (cópia em [nfephp-org/sped-efdreinf](https://github.com/nfephp-org/sped-efdreinf), `schemes/comunicacao/v1_00_00`) | Envelope do lote, até 50 eventos |
| `xmldsig-core-schema.xsd` | Versão da Receita (fixa C14N 20010315 e RSA-SHA256) | Importado pelos XSDs de evento |
| `R-1000-…-v2_01_02f.xsd` | `EFD REINF DOCUMENTATION/R-1000-NT 02_2025-v2_01_02f` deste repositório | |
| `R-4010-…-v2_01_02e.xsd`, `R-4020-…-v2_01_02e.xsd` | `EFD REINF DOCUMENTATION/R-4010 e R-4020-NT 01_2025-v2_01_02e` | |
| `R-2010`, `R-2099`, `R-4099`, `R-9000` (`v2_01_02d`) | `EFD REINF DOCUMENTATION/XSD EFD-Reinf v2.1.2d/20240930` | |

**Atualizar antes de produção.** A Receita republicou os XSDs da versão 2.1.2 depois destes arquivos (NT 03/2026, CNPJ alfanumérico, e a republicação de set/2026 sobre validação de CPF/CNPJ), mantendo os mesmos namespaces. Baixe o pacote atual na página de documentação técnica da EFD-Reinf no gov.br/sped e substitua os arquivos de mesmo evento. Os testes (`python -m pytest`) conferem que todos continuam carregando.

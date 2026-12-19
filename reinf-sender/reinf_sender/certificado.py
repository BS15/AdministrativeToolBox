"""Leitura do certificado digital ICP-Brasil tipo A1 (arquivo .pfx/.p12).

O mesmo certificado tem dois usos na EFD-Reinf:

- autenticação mútua (mTLS) na conexão HTTPS com a Receita;
- assinatura XMLDSig de cada evento.

Este módulo recebe bytes e senha e devolve um objeto
imutável com chave, certificado e os metadados que o operador precisa conferir
(titular, documento, validade).
"""

from __future__ import annotations

import contextlib
import os
import re
import secrets
import ssl
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPrivateKey
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

# OIDs ICP-Brasil gravados no subjectAltName (otherName) do certificado.
# 2.16.76.1.3.3 = CNPJ da pessoa jurídica titular (e-CNPJ)
# 2.16.76.1.3.1 = dados do titular pessoa física (nascimento + CPF), e-CPF
OID_ICP_CNPJ = x509.ObjectIdentifier("2.16.76.1.3.3")
OID_ICP_DADOS_PF = x509.ObjectIdentifier("2.16.76.1.3.1")

# Marca gravada no campo O do certificado de teste do modo simulação (``simulador.py``).
# O cliente real recusa certificado com essa marca.
MARCA_TESTE = "reinf-sender SIMULACAO"


class CertificadoInvalidoError(ValueError):
    """Arquivo, senha ou conteúdo do certificado não utilizável."""


@dataclass(frozen=True)
class CertificadoA1:
    """Chave privada + certificado do titular, prontos para mTLS e assinatura."""

    chave: RSAPrivateKey
    certificado: x509.Certificate
    cadeia: tuple[x509.Certificate, ...] = ()

    # ------------------------------------------------------------------ leitura
    @classmethod
    def de_bytes(cls, conteudo: bytes, senha: str | bytes | None) -> CertificadoA1:
        """Carrega um PKCS#12 (.pfx/.p12) a partir dos bytes e da senha."""
        if isinstance(senha, str):
            senha = senha.encode()
        try:
            chave, cert, adicionais = pkcs12.load_key_and_certificates(conteudo, senha or None)
        except ValueError as exc:
            raise CertificadoInvalidoError(
                "Não foi possível abrir o certificado: senha incorreta ou arquivo não é um .pfx/.p12 válido."
            ) from exc
        if cert is None or chave is None:
            raise CertificadoInvalidoError("O arquivo não contém certificado e chave privada (é um A1?).")
        if not isinstance(chave, RSAPrivateKey):
            raise CertificadoInvalidoError("A EFD-Reinf exige chave RSA (assinatura RSA-SHA256).")
        return cls(chave=chave, certificado=cert, cadeia=tuple(adicionais or ()))

    @classmethod
    def de_arquivo(cls, caminho: str | os.PathLike, senha: str | bytes | None) -> CertificadoA1:
        """Carrega o certificado de um arquivo .pfx/.p12 no disco."""
        caminho = Path(caminho)
        if not caminho.is_file():
            raise CertificadoInvalidoError(f"Arquivo de certificado não encontrado: {caminho}")
        return cls.de_bytes(caminho.read_bytes(), senha)

    # --------------------------------------------------------------- metadados
    @property
    def titular(self) -> str:
        """Nome comum (CN) do titular, ex. ``ORGAO EXEMPLO:12345678000199``."""
        atributos = self.certificado.subject.get_attributes_for_oid(NameOID.COMMON_NAME)
        return str(atributos[0].value) if atributos else self.certificado.subject.rfc4514_string()

    @property
    def emissor(self) -> str:
        return self.certificado.issuer.rfc4514_string()

    @property
    def valido_de(self) -> datetime:
        return self.certificado.not_valid_before_utc

    @property
    def valido_ate(self) -> datetime:
        return self.certificado.not_valid_after_utc

    @property
    def tamanho_chave(self) -> int:
        return self.chave.key_size

    @property
    def eh_teste(self) -> bool:
        """Certificado de teste gerado pelo modo simulação (só serve para a Receita simulada)."""
        orgs = self.certificado.subject.get_attributes_for_oid(NameOID.ORGANIZATION_NAME)
        return any(atributo.value == MARCA_TESTE for atributo in orgs)

    def esta_valido(self, agora: datetime | None = None) -> bool:
        agora = agora or datetime.now(UTC)
        return self.valido_de <= agora <= self.valido_ate

    @property
    def cnpj(self) -> str | None:
        """CNPJ do titular (e-CNPJ), lido do subjectAltName ICP-Brasil ou do CN."""
        valor = self._other_name(OID_ICP_CNPJ)
        if valor:
            return valor[:14]
        return self._documento_no_cn(14)

    @property
    def cpf(self) -> str | None:
        """CPF do titular (e-CPF): posições 9 a 19 do OID 2.16.76.1.3.1, ou o CN."""
        valor = self._other_name(OID_ICP_DADOS_PF)
        if valor and len(valor) >= 19:
            return valor[8:19]
        return self._documento_no_cn(11)

    def _other_name(self, oid: x509.ObjectIdentifier) -> str | None:
        try:
            san = self.certificado.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        except x509.ExtensionNotFound:
            return None
        for nome in san.get_values_for_type(x509.OtherName):
            if nome.type_id == oid:
                # Valor DER: tag + tamanho + conteúdo (OCTET/PRINTABLE/UTF8 STRING).
                texto = nome.value[2:].decode("latin-1", errors="ignore")
                return "".join(ch for ch in texto if ch.isalnum()) or None
        return None

    def _documento_no_cn(self, tamanho: int) -> str | None:
        # ICP-Brasil usa "NOME:DOCUMENTO" no CN.
        achado = re.search(rf":([0-9A-Z]{{{tamanho}}})$", self.titular)
        return achado.group(1) if achado else None

    # ------------------------------------------------------------- exportação
    def certificado_pem(self) -> bytes:
        return self.certificado.public_bytes(serialization.Encoding.PEM)

    def certificado_der_base64(self) -> str:
        """Certificado do titular em Base64 (DER), para ``<X509Certificate>``."""
        import base64

        return base64.b64encode(self.certificado.public_bytes(serialization.Encoding.DER)).decode()

    def contexto_ssl(self, ca_bundle: str | None = None) -> ssl.SSLContext:
        """Contexto TLS 1.2+ do cliente com este certificado (mTLS), pronto para o ``requests``.

        O módulo ``ssl`` só lê chave e certificado de arquivos. A chave vai para o
        disco **cifrada** com uma senha aleatória que só existe na memória, e os
        arquivos são apagados logo após a leitura (milissegundos). Nem a chave em
        claro nem a senha do .pfx tocam o disco.
        """
        contexto = ssl.create_default_context(cafile=ca_bundle) if ca_bundle else ssl.create_default_context()
        contexto.minimum_version = ssl.TLSVersion.TLSv1_2
        senha_temporaria = secrets.token_bytes(32)
        chave_cifrada = self.chave.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(senha_temporaria),
        )
        diretorio = tempfile.mkdtemp(prefix="reinf-mtls-")
        caminho_cert = os.path.join(diretorio, "cert.pem")
        caminho_chave = os.path.join(diretorio, "chave.pem")
        try:
            for caminho, conteudo in ((caminho_cert, self.certificado_pem()), (caminho_chave, chave_cifrada)):
                fd = os.open(caminho, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(fd, "wb") as arquivo:
                    arquivo.write(conteudo)
            contexto.load_cert_chain(caminho_cert, caminho_chave, password=senha_temporaria)
        finally:
            for caminho in (caminho_cert, caminho_chave):
                with contextlib.suppress(FileNotFoundError):
                    os.remove(caminho)
            with contextlib.suppress(OSError):
                os.rmdir(diretorio)
        return contexto

    def resumo(self) -> dict:
        """Metadados para exibir ao operador (nunca inclui a chave)."""
        return {
            "titular": self.titular,
            "cnpj": self.cnpj,
            "cpf": self.cpf,
            "emissor": self.emissor,
            "valido_de": self.valido_de.isoformat(),
            "valido_ate": self.valido_ate.isoformat(),
            "valido_agora": self.esta_valido(),
            "tamanho_chave": self.tamanho_chave,
            "teste": self.eh_teste,
        }

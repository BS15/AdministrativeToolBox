"""Fixtures da transmissão EFD-Reinf: certificado A1 de teste e eventos mínimos."""

from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID

from reinf_sender import CertificadoA1, gerar_id_evento
from reinf_sender.certificado import OID_ICP_CNPJ

CNPJ_TESTE = "12345678000199"
SENHA_TESTE = "senha-teste"
NS_R4099 = "http://www.reinf.esocial.gov.br/schemas/evt4099FechamentoDirf/v2_01_02"


def _gerar_pfx(cnpj: str = CNPJ_TESTE, validade_dias: int = 365, senha: str = SENHA_TESTE) -> bytes:
    chave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    nome = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, f"ORGAO TESTE:{cnpj}")])
    agora = datetime.now(UTC)
    # otherName ICP-Brasil: PrintableString (tag 0x13) com o CNPJ.
    other_name = x509.OtherName(OID_ICP_CNPJ, bytes([0x13, len(cnpj)]) + cnpj.encode())
    cert = (
        x509.CertificateBuilder()
        .subject_name(nome)
        .issuer_name(nome)
        .public_key(chave.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(agora - timedelta(days=max(1, 2 - validade_dias)))
        .not_valid_after(agora + timedelta(days=validade_dias))
        .add_extension(x509.SubjectAlternativeName([other_name]), critical=False)
        .sign(chave, hashes.SHA256())
    )
    return pkcs12.serialize_key_and_certificates(
        b"teste", chave, cert, None, serialization.BestAvailableEncryption(senha.encode())
    )


@pytest.fixture(scope="session")
def pfx_bytes() -> bytes:
    return _gerar_pfx()


@pytest.fixture(scope="session")
def certificado(pfx_bytes) -> CertificadoA1:
    return CertificadoA1.de_bytes(pfx_bytes, SENHA_TESTE)


@pytest.fixture
def pfx_vencido() -> bytes:
    return _gerar_pfx(validade_dias=-2)


def evento_r4099(sequencial: int = 1, tp_amb: str = "2", per_apur: str = "2026-11") -> bytes:
    """R-4099 (fechamento série 4000) mínimo e válido no XSD, ainda sem assinatura."""
    id_evento = gerar_id_evento(1, CNPJ_TESTE, datetime(2026, 12, 7, 10, 0, 0, tzinfo=UTC), sequencial)
    return (
        f'<Reinf xmlns="{NS_R4099}"><evtFech id="{id_evento}">'
        f"<ideEvento><perApur>{per_apur}</perApur><tpAmb>{tp_amb}</tpAmb><procEmi>1</procEmi>"
        f"<verProc>reinf-sender-1.0</verProc></ideEvento>"
        f"<ideContri><tpInsc>1</tpInsc><nrInsc>{CNPJ_TESTE[:8]}</nrInsc></ideContri>"
        f"<infoFech><fechRet>0</fechRet></infoFech>"
        f"</evtFech></Reinf>"
    ).encode()


@pytest.fixture
def gerar_evento():
    return evento_r4099

"""Fixtures da transmissão EFD-Reinf: certificado A1 de teste e eventos mínimos."""

import pytest

from reinf_sender import CertificadoA1

from .fabrica import CNPJ_TESTE, NS_R4099, SENHA_TESTE, _gerar_pfx, evento_r4099

__all__ = ["CNPJ_TESTE", "NS_R4099", "SENHA_TESTE", "_gerar_pfx", "evento_r4099"]


@pytest.fixture(scope="session")
def pfx_bytes() -> bytes:
    return _gerar_pfx()


@pytest.fixture(scope="session")
def certificado(pfx_bytes) -> CertificadoA1:
    return CertificadoA1.de_bytes(pfx_bytes, SENHA_TESTE)


@pytest.fixture
def pfx_vencido() -> bytes:
    return _gerar_pfx(validade_dias=-2)


@pytest.fixture
def gerar_evento():
    return evento_r4099

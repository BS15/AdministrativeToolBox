import os
import stat

import pytest

from reinf_sender import CertificadoA1, CertificadoInvalidoError

from .conftest import CNPJ_TESTE, SENHA_TESTE


def test_le_metadados_do_a1(certificado):
    assert certificado.cnpj == CNPJ_TESTE
    assert certificado.cpf is None
    assert certificado.titular == f"ORGAO TESTE:{CNPJ_TESTE}"
    assert certificado.tamanho_chave == 2048
    assert certificado.esta_valido()
    assert "chave" not in certificado.resumo()


def test_senha_errada_vira_erro_legivel(pfx_bytes):
    with pytest.raises(CertificadoInvalidoError, match="senha incorreta"):
        CertificadoA1.de_bytes(pfx_bytes, "errada")


def test_arquivo_inexistente(tmp_path):
    with pytest.raises(CertificadoInvalidoError, match="não encontrado"):
        CertificadoA1.de_arquivo(tmp_path / "nao-existe.pfx", SENHA_TESTE)


def test_certificado_vencido_e_detectado(pfx_vencido):
    assert not CertificadoA1.de_bytes(pfx_vencido, SENHA_TESTE).esta_valido()


def test_pem_temporario_restrito_e_apagado(certificado):
    with certificado.arquivos_pem_temporarios() as (cert, chave):
        assert stat.S_IMODE(os.stat(chave).st_mode) == 0o600
        with open(cert, "rb") as arquivo:
            assert arquivo.read().startswith(b"-----BEGIN CERTIFICATE-----")
    assert not os.path.exists(cert)
    assert not os.path.exists(chave)

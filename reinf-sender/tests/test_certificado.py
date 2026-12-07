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


def test_contexto_ssl_nao_deixa_arquivos(certificado, tmp_path, monkeypatch):
    import ssl
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    gravados = []
    original = ssl.SSLContext.load_cert_chain

    def espiao(self, certfile, keyfile=None, password=None):
        with open(keyfile, "rb") as arquivo:
            gravados.append(arquivo.read())
        return original(self, certfile, keyfile, password)

    monkeypatch.setattr(ssl.SSLContext, "load_cert_chain", espiao)
    contexto = certificado.contexto_ssl()
    assert contexto.minimum_version >= ssl.TLSVersion.TLSv1_2
    assert b"ENCRYPTED PRIVATE KEY" in gravados[0]  # chave nunca em claro no disco
    assert list(tmp_path.iterdir()) == []

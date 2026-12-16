"""Número do CR no Início do Portal (2026-12-15).

Vem do retrato `dominio.filiado` (sem chamada nova ao Shooting House). O que
não pode falhar: cada um vê só o próprio número, e sem dado o cartão diz
"Não informado" em vez de ficar vazio ou mostrar zero."""
import sqlite3

from tests.conftest import EMPRESA_A, semear_filiado


def _com_cr(cpf, numero):
    from motor_ia.conexao import DOMAIN_DB
    con = sqlite3.connect(DOMAIN_DB)
    con.execute("UPDATE filiado SET cr_numero = ? WHERE empresa_id = ? AND cpf = ?",
                (numero, EMPRESA_A, cpf))
    con.commit()
    con.close()


def _cartao(html):
    inicio = html.index('id="cartao-cr"')
    return html[inicio:inicio + 900]


def test_cliente_ve_o_proprio_numero_e_nao_o_do_outro(portal):
    semear_filiado(EMPRESA_A, "11111111111", "Ana Teste")
    semear_filiado(EMPRESA_A, "22222222222", "Bruno Teste")
    _com_cr("11111111111", "CR-ANA-123456")
    _com_cr("22222222222", "CR-BRUNO-654321")
    html = portal.get("/portal").get_data(as_text=True)
    assert "CR-ANA-123456" in _cartao(html)
    assert "CR-BRUNO-654321" not in html


def test_sem_numero_diz_nao_informado(portal):
    semear_filiado(EMPRESA_A, "11111111111", "Ana Teste")
    html = portal.get("/portal").get_data(as_text=True)
    assert "Não informado" in _cartao(html)


def test_quem_nao_e_filiado_tambem_ve_nao_informado(portal):
    html = portal.get("/portal").get_data(as_text=True)
    assert "Não informado" in _cartao(html)


def test_ficha_do_cliente_no_painel_traz_o_cr_do_retrato(painel):
    semear_filiado(EMPRESA_A, "11111111111", "Ana Teste")
    _com_cr("11111111111", "CR-ANA-123456")
    dados = painel.get("/api/clientes/CLI-000001").get_json()
    assert dados["filiado"]["cr_numero"] == "CR-ANA-123456"


def test_vencimento_do_cr_aparece_e_sem_data_diz_nao_informado(portal):
    from motor_ia.conexao import DOMAIN_DB
    semear_filiado(EMPRESA_A, "11111111111", "Ana Teste")
    _com_cr("11111111111", "CR-ANA-123456")
    assert "Vencimento não informado" in _cartao(portal.get("/portal").get_data(as_text=True))
    con = sqlite3.connect(DOMAIN_DB)
    con.execute("UPDATE filiado SET cr_validade = '2027-03-09' WHERE cpf = '11111111111'")
    con.commit()
    con.close()
    assert "Vencimento: 09/03/2027" in _cartao(portal.get("/portal").get_data(as_text=True))

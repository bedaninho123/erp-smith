"""Filtro de anuidade vencida / a vencer na lista de Filiados (cobrança).
Quem não tem data não entra em nenhum: "não sei" não é "venceu"."""
from datetime import date

from domain.clube_tiro import motor_filiados
from tests.conftest import EMPRESA_A, EMPRESA_B, semear_filiado

HOJE = date(2026, 12, 15)


def _nomes(**kw):
    return {f["nome"] for f in motor_filiados.listar_panorama(EMPRESA_A, hoje=HOJE, **kw)}


def _cenario():
    for cpf, nome, validade in [
        ("30000000001", "Venceu ontem", "2026-12-14"),
        ("30000000002", "Vence hoje", "2026-12-15"),
        ("30000000003", "Vence em 10 dias", "2026-12-25"),
        ("30000000004", "Vence em 30 dias", "2027-01-14"),
        ("30000000005", "Vence em 31 dias", "2027-01-15"),
        ("30000000006", "Sem data", None),
    ]:
        semear_filiado(EMPRESA_A, cpf, nome, anuidade_validade=validade)
    semear_filiado(EMPRESA_B, "30000000009", "Outra empresa", anuidade_validade="2020-01-01")


def test_vencidas(banco):
    _cenario()
    assert _nomes(anuidade="vencida") == {"Venceu ontem"}


def test_a_vencer_em_30_dias_inclui_hoje_e_o_ultimo_dia(banco):
    _cenario()
    assert _nomes(anuidade="vence_30") == {"Vence hoje", "Vence em 10 dias", "Vence em 30 dias"}


def test_a_vencer_em_7_dias(banco):
    _cenario()
    assert _nomes(anuidade="vence_7") == {"Vence hoje"}


def test_sem_filtro_e_valor_desconhecido_trazem_todos_da_empresa(banco):
    _cenario()
    assert len(_nomes()) == 6
    assert _nomes(anuidade="lixo; DROP TABLE filiado") == _nomes()


def test_ordenar_por_vencimento(banco):
    _cenario()
    lista = motor_filiados.listar_panorama(EMPRESA_A, hoje=HOJE, ordenar_por="vencimento")
    assert [f["nome"] for f in lista][0] == "Venceu ontem"
    assert lista[-1]["nome"] == "Sem data"


def test_rota_do_painel_aceita_o_filtro(painel):
    semear_filiado(EMPRESA_A, "30000000001", "Vencida Antiga", anuidade_validade="2020-01-01")
    semear_filiado(EMPRESA_A, "30000000002", "Longe", anuidade_validade="2099-01-01")
    dados = painel.get("/api/filiados/panorama?anuidade=vencida").get_json()
    assert [f["nome"] for f in dados["filiados"]] == ["Vencida Antiga"]

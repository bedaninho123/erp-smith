"""Caixa: o fechamento precisa bater com o que foi lançado, o dinheiro de
cada empresa não se mistura, e uma empresa não enxerga a outra."""
import pytest

from core import motor_caixa, motor_log_administrativo
from core.motor_caixa import VendaInvalida
from domain.clube_tiro.db.semear_caixa import semear
from tests.conftest import EMPRESA_A, EMPRESA_B


@pytest.fixture
def itens(banco):
    semear()
    return {i["nome"]: i["item_id"] for i in motor_caixa.listar_itens(EMPRESA_A)}


def _linhas(itens, linhas):
    return [{"item_id": itens[n], "quantidade": q, "valor_unitario": v} for n, q, v in linhas]


def _pagos(pagamentos):
    return [{"caixa": c, "forma": f, "valor": v} for c, f, v in pagamentos]


def _abrir(itens, linhas, empresa=EMPRESA_A, **kw):
    return motor_caixa.salvar_comanda(empresa, _linhas(itens, linhas), "Recepção", **kw)


def _vender(itens, linhas, pagamentos, empresa=EMPRESA_A, dia=None, **kw):
    venda = _abrir(itens, linhas, empresa, **kw)
    motor_caixa.pagar_comanda(empresa, venda, _pagos(pagamentos), "Recepção", dia=dia)
    return venda


def _hoje(empresa=EMPRESA_A):
    hoje = motor_caixa.hoje_local()
    return motor_caixa.fechamento(empresa, hoje, hoje)


def test_preco_vem_do_cadastro_e_socio_paga_menos(itens):
    _vender(itens, [("Munição .380 (unidade)", 10, 1)], [("Loja", "pix", 5900)])
    _vender(itens, [("Munição .380 (unidade)", 10, 1)], [("Loja", "debito", 4900)], socio=True)

    dia = _hoje()

    assert dia["total"] == 10800
    assert dia["caixas"]["Loja"]["formas"]["pix"] == 5900
    assert dia["caixas"]["Loja"]["formas"]["debito"] == 4900
    assert dia["produtos"][0]["quantidade"] == 20


def test_cada_caixa_precisa_bater_sozinho(itens):
    linhas = [("Filiação", 1, 65000), ("Alvo papel/metálico", 2, None)]
    with pytest.raises(VendaInvalida):
        # O total confere, mas o dinheiro da associação foi para a loja.
        _vender(itens, linhas, [("Loja", "pix", 66000)])
    assert _hoje()["vendas"] == []
    motor_caixa.cancelar_venda(EMPRESA_A, motor_caixa.listar_abertas(EMPRESA_A)[0]["venda_id"], "teste", "Gestor")

    _vender(itens, linhas, [("Associação", "pix", 65000), ("Loja", "dinheiro", 1000)])

    dia = _hoje()
    assert dia["caixas"]["Associação"]["total"] == 65000
    assert dia["caixas"]["Loja"]["total"] == 1000


def test_cancelada_sai_da_conta_mas_continua_na_lista(itens):
    venda = _vender(itens, [("Outros", 1, 500)], [("Loja", "dinheiro", 500)])
    with pytest.raises(VendaInvalida):
        motor_caixa.cancelar_venda(EMPRESA_A, venda, "  ", "Gestor")

    motor_caixa.cancelar_venda(EMPRESA_A, venda, "Lançada em dobro", "Gestor")

    dia = _hoje()
    assert dia["total"] == 0 and dia["produtos"] == []
    assert dia["vendas"][0]["motivo_cancelamento"] == "Lançada em dobro"


@pytest.mark.parametrize("quantidade", [0, -1, 1.5, "2", True])
def test_quantidade_invalida(itens, quantidade):
    with pytest.raises(VendaInvalida):
        _vender(itens, [("Outros", quantidade, 500)], [("Loja", "pix", 500)])


def test_item_sem_preco_exige_valor_e_data_futura_nao_entra(itens):
    with pytest.raises(VendaInvalida):
        _vender(itens, [("Filiação", 1, None)], [("Associação", "pix", 100)])
    with pytest.raises(VendaInvalida):
        _vender(itens, [("Outros", 1, 500)], [("Loja", "pix", 500)], dia="2999-01-01")


def test_uma_empresa_nao_ve_nem_usa_nem_cancela_o_caixa_da_outra(itens):
    venda = _vender(itens, [("Outros", 1, 500)], [("Loja", "pix", 500)])

    assert _hoje(EMPRESA_B)["vendas"] == []
    with pytest.raises(VendaInvalida):
        _vender(itens, [("Outros", 1, 500)], [("Loja", "pix", 500)], empresa=EMPRESA_B)
    with pytest.raises(VendaInvalida):
        motor_caixa.cancelar_venda(EMPRESA_B, venda, "x", "outro")
    with pytest.raises(VendaInvalida):
        motor_caixa.atualizar_preco(EMPRESA_B, itens["Outros"], 100, None)


def test_comanda_aberta_edita_e_so_vira_venda_quando_paga(itens):
    venda = _abrir(itens, [("Alvo papel/metálico", 1, None)])
    outra = _abrir(itens, [])
    numeros = [motor_caixa.obter_comanda(EMPRESA_A, v)["comanda"] for v in (venda, outra)]
    assert numeros == ["1", "2"]
    motor_caixa.cancelar_venda(EMPRESA_A, outra, "", "Recepção", gestor=False)
    motor_caixa.salvar_comanda(
        EMPRESA_A, _linhas(itens, [("Alvo papel/metálico", 3, None)]), "Recepção",
        venda_id=venda, versao=1)
    with pytest.raises(VendaInvalida):  # tela desatualizada
        motor_caixa.salvar_comanda(
            EMPRESA_A, [], "Recepção", venda_id=venda, versao=1)
    assert _hoje()["total"] == 0
    assert motor_caixa.listar_abertas(EMPRESA_A)[0]["total"] == 1500

    motor_caixa.pagar_comanda(EMPRESA_A, venda, _pagos([("Loja", "pix", 1500)]), "Recepção")

    assert _hoje()["total"] == 1500 and motor_caixa.listar_abertas(EMPRESA_A) == []
    with pytest.raises(VendaInvalida):
        motor_caixa.salvar_comanda(EMPRESA_A, [], "Recepção", venda_id=venda)


def test_preco_de_quem_ja_esta_na_comanda_nao_muda(itens):
    venda = _abrir(itens, [("Alvo papel/metálico", 1, None)])
    motor_caixa.atualizar_preco(EMPRESA_A, itens["Alvo papel/metálico"], 900, None)

    motor_caixa.salvar_comanda(
        EMPRESA_A, _linhas(itens, [("Alvo papel/metálico", 2, None)]), "Recepção",
        venda_id=venda)

    assert motor_caixa.obter_comanda(EMPRESA_A, venda)["total"] == 1000


def test_reabrir_tira_o_pagamento_registra_e_mantem_o_dia(itens):
    venda = _vender(itens, [("Outros", 1, 500)], [("Loja", "pix", 500)], dia="2026-01-05")

    motor_caixa.reabrir_comanda(EMPRESA_A, venda, "Era dinheiro", "Gestor")
    assert motor_caixa.fechamento(EMPRESA_A, "2026-01-05", "2026-01-05")["total"] == 0
    motor_caixa.pagar_comanda(EMPRESA_A, venda, _pagos([("Loja", "dinheiro", 500)]), "Gestor")

    dia = motor_caixa.fechamento(EMPRESA_A, "2026-01-05", "2026-01-05")
    assert dia["caixas"]["Loja"]["formas"]["dinheiro"] == 500
    registro = motor_log_administrativo.listar(EMPRESA_A)[0]
    assert registro["tipo_evento"] == "CAIXA_COMANDA_REABERTA"
    assert "PIX" in registro["valor_anterior"]


def test_recepcao_nao_cancela_com_itens_nem_reabre_nem_muda_preco(itens, painel_atendente):
    r = painel_atendente.post("/api/caixa/comandas", json={
        "itens": [{"item_id": itens["Outros"], "quantidade": 1, "valor_unitario": 500}],
    })
    assert r.status_code == 200
    url = f"/api/caixa/comandas/{r.get_json()['comanda']['venda_id']}"

    assert painel_atendente.post(url + "/cancelar", json={"motivo": "x"}).status_code == 400
    pago = painel_atendente.post(url + "/pagar", json={
        "pagamentos": [{"caixa": "Loja", "forma": "pix", "valor": 500}]})
    assert pago.get_json()["comanda"]["status"] == "Paga"
    assert painel_atendente.post(url + "/reabrir", json={"motivo": "x"}).status_code == 403
    assert painel_atendente.post(
        f"/api/caixa/itens/{itens['Outros']}", json={"preco": 1}).status_code == 403
    assert painel_atendente.get("/api/caixa/fechamento").get_json()["total"] == 500

    # Aberta por engano e vazia: a própria recepção descarta.
    vazia = painel_atendente.post("/api/caixa/comandas", json={"itens": []})
    url = f"/api/caixa/comandas/{vazia.get_json()['comanda']['venda_id']}"
    assert painel_atendente.post(url + "/cancelar", json={}).status_code == 200


@pytest.mark.parametrize("tipo, valor, desconto", [("valor", 1000, 1000), ("percentual", 1000, 6600)])
def test_desconto_divide_entre_as_empresas_e_fecha_no_centavo(itens, tipo, valor, desconto):
    venda = _abrir(itens, [("Filiação", 1, 65000), ("Alvo papel/metálico", 2, None)],
                   desconto_tipo=tipo, desconto_valor=valor)
    devido = motor_caixa.ratear({"Associação": 65000, "Loja": 1000}, desconto)
    assert sum(devido.values()) == 66000 - desconto

    motor_caixa.pagar_comanda(
        EMPRESA_A, venda, _pagos([(c, "pix", v) for c, v in devido.items()]), "Recepção")

    dia = _hoje()
    assert dia["total"] == 66000 - desconto and dia["descontos"] == desconto
    assert dia["vendas"][0]["desconto_por"] == "Recepção"


@pytest.mark.parametrize("tipo, valor", [("valor", 501), ("percentual", 10001), ("outro", 1), ("valor", -1)])
def test_desconto_invalido(itens, tipo, valor):
    with pytest.raises(VendaInvalida):
        _abrir(itens, [("Outros", 1, 500)], desconto_tipo=tipo, desconto_valor=valor)


def test_cortesia_total_fecha_sem_pagamento_e_nao_conta_como_vazia(itens):
    venda = _abrir(itens, [("Outros", 1, 500)], desconto_tipo="percentual", desconto_valor=10000)
    with pytest.raises(VendaInvalida):
        motor_caixa.cancelar_venda(EMPRESA_A, venda, "x", "Recepção", gestor=False)

    motor_caixa.pagar_comanda(EMPRESA_A, venda, [], "Recepção")

    assert _hoje()["total"] == 0 and _hoje()["descontos"] == 500


def test_gaveta_so_existe_depois_de_definida_e_acompanha_o_dinheiro(itens):
    assert motor_caixa.saldo_gaveta(EMPRESA_A) is None
    # Antes de definir não conta: o valor inicial é o que há na gaveta AGORA.
    _vender(itens, [("Outros", 1, 700)], [("Loja", "dinheiro", 700)])
    motor_caixa.definir_gaveta(EMPRESA_A, 20000, "Gestor")
    assert motor_caixa.saldo_gaveta(EMPRESA_A)["saldo"] == 20000

    dinheiro = _vender(itens, [("Outros", 1, 5000)], [("Loja", "dinheiro", 5000)])
    _vender(itens, [("Outros", 1, 3000)], [("Loja", "pix", 3000)])
    _vender(itens, [("Filiação", 1, 65000), ("Outros", 1, 1000)],
            [("Associação", "dinheiro", 65000), ("Loja", "debito", 1000)])

    assert motor_caixa.saldo_gaveta(EMPRESA_A)["saldo"] == 20000 + 5000 + 65000

    motor_caixa.reabrir_comanda(EMPRESA_A, dinheiro, "erro", "Gestor")
    assert motor_caixa.saldo_gaveta(EMPRESA_A)["saldo"] == 20000 + 65000
    motor_caixa.pagar_comanda(EMPRESA_A, dinheiro, _pagos([("Loja", "pix", 5000)]), "Gestor")
    assert motor_caixa.saldo_gaveta(EMPRESA_A)["saldo"] == 20000 + 65000
    motor_caixa.cancelar_venda(EMPRESA_A, dinheiro, "outro erro", "Gestor")
    assert motor_caixa.saldo_gaveta(EMPRESA_A)["saldo"] == 20000 + 65000


def test_acertar_a_gaveta_recomeca_a_conta_e_registra_o_saldo_de_antes(itens):
    motor_caixa.definir_gaveta(EMPRESA_A, 10000, "Gestor")
    _vender(itens, [("Outros", 1, 2000)], [("Loja", "dinheiro", 2000)])

    motor_caixa.definir_gaveta(EMPRESA_A, 11500, "Gestor")

    assert motor_caixa.saldo_gaveta(EMPRESA_A)["saldo"] == 11500
    registros = [r for r in motor_log_administrativo.listar(EMPRESA_A)
                 if r["tipo_evento"] == "CAIXA_GAVETA_DEFINIDA"]
    assert len(registros) == 2
    ultimo = next(r for r in registros if r["valor_anterior"])
    assert "120,00" in ultimo["valor_anterior"] and "115,00" in ultimo["valor_novo"]


@pytest.mark.parametrize("valor", [-1, 1.5, "100", True, None])
def test_gaveta_valor_invalido(banco, valor):
    with pytest.raises(VendaInvalida):
        motor_caixa.definir_gaveta(EMPRESA_A, valor, "Gestor")


def test_gaveta_e_por_empresa_e_so_o_gestor_define(itens, painel, painel_atendente):
    motor_caixa.definir_gaveta(EMPRESA_A, 5000, "Gestor")

    assert motor_caixa.saldo_gaveta(EMPRESA_B) is None
    assert painel_atendente.post("/api/caixa/gaveta", json={"valor": 1}).status_code == 403
    assert painel_atendente.get("/api/caixa").get_json()["gaveta"]["saldo"] == 5000
    assert painel.post("/api/caixa/gaveta", json={"valor": 0}).get_json()["gaveta"]["saldo"] == 0


def test_troco_e_gravado_e_a_gaveta_continua_igual_a_venda(itens):
    motor_caixa.definir_gaveta(EMPRESA_A, 10000, "Gestor")
    venda = _abrir(itens, [("Outros", 1, 3500)])

    motor_caixa.pagar_comanda(EMPRESA_A, venda, _pagos([("Loja", "dinheiro", 3500)]), "Recepção",
                              dinheiro_entregue=5000)

    gaveta = motor_caixa.saldo_gaveta(EMPRESA_A)
    assert (gaveta["recebido"], gaveta["troco"], gaveta["saldo"]) == (3500 + 1500, 1500, 13500)
    dia = _hoje()
    assert dia["troco"] == 1500 and dia["total"] == 3500
    comanda = dia["vendas"][0]
    assert (comanda["dinheiro_entregue"], comanda["troco"]) == (5000, 1500)

    motor_caixa.reabrir_comanda(EMPRESA_A, venda, "erro", "Gestor")
    assert motor_caixa.saldo_gaveta(EMPRESA_A)["troco"] == 0 and _hoje()["troco"] == 0


def test_sem_valor_entregue_nao_ha_troco_e_so_dinheiro_conta(itens):
    sem = _abrir(itens, [("Outros", 1, 1000)])
    motor_caixa.pagar_comanda(EMPRESA_A, sem, _pagos([("Loja", "dinheiro", 1000)]), "Recepção")
    pix = _abrir(itens, [("Outros", 1, 1000)])
    motor_caixa.pagar_comanda(EMPRESA_A, pix, _pagos([("Loja", "pix", 1000)]), "Recepção",
                              dinheiro_entregue=9999)

    assert _hoje()["troco"] == 0


def test_dinheiro_entregue_menor_que_o_devido_e_recusado(itens):
    venda = _abrir(itens, [("Outros", 1, 1000)])
    with pytest.raises(VendaInvalida):
        motor_caixa.pagar_comanda(EMPRESA_A, venda, _pagos([("Loja", "dinheiro", 1000)]), "Recepção",
                                  dinheiro_entregue=900)
    assert motor_caixa.obter_comanda(EMPRESA_A, venda)["status"] == "Aberta"


def test_item_novo_aparece_na_lista_e_pode_ser_vendido(itens):
    antes = len(motor_caixa.listar_itens(EMPRESA_A))
    agua = motor_caixa.criar_item(EMPRESA_A, "  Água  ", "bar e loja", "Loja", 400, 350)
    prova = motor_caixa.criar_item(EMPRESA_A, "Prova REINIT", "Provas e campeonatos", "Loja")
    nova = motor_caixa.criar_item(EMPRESA_A, "Boné", "Brindes", "Loja", 5000)

    itens = {i["item_id"]: i for i in motor_caixa.listar_itens(EMPRESA_A)}
    assert len(itens) == antes + 3
    assert itens[agua]["nome"] == "Água" and itens[agua]["categoria"] == "Bar e loja"
    assert itens[prova]["preco"] is None and itens[nova]["categoria"] == "Brindes"

    venda = motor_caixa.salvar_comanda(
        EMPRESA_A, [{"item_id": agua, "quantidade": 2, "valor_unitario": 1}, {"item_id": prova, "quantidade": 1, "valor_unitario": 12000}],
        "Recepção", cliente_nome="Teste")
    assert motor_caixa.obter_comanda(EMPRESA_A, venda)["total"] == 800 + 12000


@pytest.mark.parametrize("campos", [
    dict(nome="", categoria="Bar e loja", caixa="Loja"),
    dict(nome="X", categoria="", caixa="Loja"),
    dict(nome="X", categoria="Bar e loja", caixa="Outra"),
    dict(nome="X", categoria="Bar e loja", caixa="Loja", preco=-5),
    dict(nome="X", categoria="Bar e loja", caixa="Loja", preco=1.5),
    dict(nome="X", categoria="Bar e loja", caixa="Loja", preco_socio=300),
])
def test_item_novo_invalido(itens, campos):
    with pytest.raises(VendaInvalida):
        motor_caixa.criar_item(EMPRESA_A, **campos)


def test_item_repetido_na_mesma_categoria_e_recusado(itens):
    motor_caixa.criar_item(EMPRESA_A, "Água", "Bar e loja", "Loja", 400)
    with pytest.raises(VendaInvalida):
        motor_caixa.criar_item(EMPRESA_A, "água", "BAR E LOJA", "Loja", 500)


def test_item_removido_some_da_lista_mas_a_venda_antiga_continua(itens):
    agua = motor_caixa.criar_item(EMPRESA_A, "Água", "Bar e loja", "Loja", 400)
    venda = _vender_ids(agua)
    motor_caixa.remover_item(EMPRESA_A, agua)

    assert agua not in {i["item_id"] for i in motor_caixa.listar_itens(EMPRESA_A)}
    assert _hoje()["produtos"][0]["nome"] == "Água"
    with pytest.raises(VendaInvalida):
        motor_caixa.salvar_comanda(EMPRESA_A, [{"item_id": agua, "quantidade": 1, "valor_unitario": 1}], "Recepção")


def test_item_e_por_empresa_e_so_o_gestor_cadastra(itens, painel, painel_atendente):
    assert painel_atendente.post("/api/caixa/itens", json={"nome": "X"}).status_code == 403
    r = painel.post("/api/caixa/itens", json={"nome": "Água", "categoria": "Bar e loja", "caixa": "Loja", "preco": 400})
    assert r.status_code == 200
    assert not [i for i in motor_caixa.listar_itens(EMPRESA_B) if i["nome"] == "Água"]
    assert painel_atendente.post(f"/api/caixa/itens/{r.get_json()['item_id']}/remover").status_code == 403


def _vender_ids(item_id):
    venda = motor_caixa.salvar_comanda(
        EMPRESA_A, [{"item_id": item_id, "quantidade": 1, "valor_unitario": 1}], "Recepção", cliente_nome="Teste")
    motor_caixa.pagar_comanda(EMPRESA_A, venda, _pagos([("Loja", "pix", 400)]), "Recepção")
    return venda

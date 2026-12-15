"""A sincronização do clube que parou em novembro sem deixar rastro
(2026-12-15). O que estes testes protegem:

- a thread de fundo nunca morre por causa de uma rodada;
- lista que não veio não suspende a habitualidade;
- quem sempre falha vai para o fim da fila, em vez de ocupar uma vaga
  de toda rodada para sempre;
- a tela recebe a data mais recente, quantos estão atrasados e por quê.
"""
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from domain.clube_tiro import motor_filiados, sincronizar_habitualidade
from integracoes.shooting_house import ShootingHouseIndisponivel
from tests.conftest import EMPRESA_A
from tests.test_habitualidade_clube import dominio  # noqa: F401  (fixture)


def _filiado(n):
    return {"idatirador": n, "matricula": f"F{n}", "nome": f"Atirador {n}",
            "cpf": f"{n:011d}", "email": None, "status_filiacao": "Ativo"}


def _ids(quantos):
    return [motor_filiados.salvar_filiado(EMPRESA_A, _filiado(n)) for n in range(1, quantos + 1)]


# --------------------------------------------------------------------
# Fila
# --------------------------------------------------------------------

def test_quem_falha_vai_para_o_fim_da_fila(dominio):
    a, b, c = _ids(3)
    # todos já consultados uma vez; "a" é o mais antigo
    for fid in (a, b, c):
        motor_filiados.registrar_habitualidade(EMPRESA_A, fid, 1, "2026-08-01")
    con = sqlite3.connect(dominio)
    for fid, dia in ((a, "01"), (b, "02"), (c, "03")):
        con.execute("UPDATE filiado SET sincronizado_em = ?, sincronizacao_tentativa_em = ? "
                    "WHERE filiado_id = ?", (f"2026-11-{dia}T10:00:00Z",) * 2 + (fid,))
    con.commit(); con.close()

    assert [f["filiado_id"] for f in motor_filiados.proximos_a_sincronizar(EMPRESA_A, 3)] == [a, b, c]

    motor_filiados.registrar_habitualidade(EMPRESA_A, a, None, None, erro="HTTP 502")

    # "a" falhou agora: tentativa recente, vai para o fim, mesmo com o
    # sincronizado_em de novembro continuando o mais antigo.
    assert [f["filiado_id"] for f in motor_filiados.proximos_a_sincronizar(EMPRESA_A, 3)] == [b, c, a]


def test_falha_mantem_o_retrato_anterior_e_nao_mexe_na_data_da_lista(dominio):
    (a,) = _ids(1)
    motor_filiados.registrar_habitualidade(EMPRESA_A, a, 7, "2026-08-01")
    con = sqlite3.connect(dominio)
    antes = con.execute("SELECT atualizado_em, sincronizado_em FROM filiado").fetchone()
    con.close()

    motor_filiados.registrar_habitualidade(EMPRESA_A, a, None, None, erro="HTTP 503")

    con = sqlite3.connect(dominio)
    depois = con.execute("SELECT atualizado_em, sincronizado_em, participacoes_12m "
                         "FROM filiado").fetchone()
    con.close()
    assert depois[0] == antes[0]          # "lista atualizada em" não é afetada
    assert depois[1] == antes[1]          # retrato antigo continua datado
    assert depois[2] == 7                 # e continua com os números


# --------------------------------------------------------------------
# Resumo da tela
# --------------------------------------------------------------------

def test_resumo_conta_atrasados_erros_e_motivos(dominio):
    a, b, c, d = _ids(4)
    agora = datetime(2026, 12, 15, 12, 0, tzinfo=timezone.utc)
    con = sqlite3.connect(dominio)
    # a: em dia (ontem); b: velho (novembro); c: nunca consultado; d: velho e com erro
    con.execute("UPDATE filiado SET sincronizado_em='2026-12-14T10:00:00Z', participacoes_12m=3 WHERE filiado_id=?", (a,))
    con.execute("UPDATE filiado SET sincronizado_em='2026-11-27T10:00:00Z', participacoes_12m=3 WHERE filiado_id=?", (b,))
    con.execute("UPDATE filiado SET sincronizado_em='2026-11-20T10:00:00Z', participacoes_12m=3, "
                "sincronizacao_erro='HTTP 502' WHERE filiado_id=?", (d,))
    con.commit(); con.close()

    r = motor_filiados.resumo_do_clube(EMPRESA_A, agora=agora)

    assert r["total"] == 4
    assert r["atrasados"] == 3                     # b, c (nunca) e d
    assert r["com_erro"] == 1
    assert r["motivos_de_erro"] == [{"motivo": "HTTP 502", "quantos": 1}]
    assert r["mais_recente"] == "2026-12-14T10:00:00Z"
    assert r["mais_antigo"] == "2026-11-20T10:00:00Z"
    assert r["lista_atualizada_em"]                # a lista passou por todos


def test_inativo_nao_entra_na_contagem_de_atrasados(dominio):
    (a,) = _ids(1)
    inativo = dict(_filiado(9), status_filiacao="Inativo")
    motor_filiados.salvar_filiado(EMPRESA_A, inativo)

    assert motor_filiados.resumo_do_clube(EMPRESA_A)["total"] == 1


# --------------------------------------------------------------------
# Rodada: lista que falha não suspende a habitualidade
# --------------------------------------------------------------------

def test_lista_que_falha_ainda_consulta_a_habitualidade(dominio, monkeypatch):
    a, b = _ids(2)

    def lista_fora(somente_ativos=False):
        raise ShootingHouseIndisponivel("Shooting House respondeu HTTP 502.")

    monkeypatch.setattr(sincronizar_habitualidade, "listar_filiados", lista_fora)
    monkeypatch.setattr(sincronizar_habitualidade, "sincronizar_modalidades",
                        lambda empresa_id: {"erro": None})
    monkeypatch.setattr(sincronizar_habitualidade, "consultar_habitualidade",
                        lambda cpf: {"habitualidades": {}})
    monkeypatch.setattr(sincronizar_habitualidade, "PAUSA_SEGUNDOS", 0)

    saida = sincronizar_habitualidade.sincronizar(EMPRESA_A, limite=10)

    assert saida["lista"]["erro"] == "Shooting House respondeu HTTP 502."
    assert saida["habitualidade"]["consultados"] == 2


def test_somente_lista_continua_sem_consultar_habitualidade(dominio, monkeypatch):
    _ids(1)
    monkeypatch.setattr(sincronizar_habitualidade, "listar_filiados", lambda somente_ativos=False: [])
    monkeypatch.setattr(sincronizar_habitualidade, "sincronizar_modalidades",
                        lambda empresa_id: {"erro": None})

    saida = sincronizar_habitualidade.sincronizar(EMPRESA_A, limite=10, somente_lista=True)

    assert saida["habitualidade"] is None


# --------------------------------------------------------------------
# A thread nunca morre
# --------------------------------------------------------------------

def test_loop_sobrevive_a_uma_rodada_que_explode(monkeypatch, capsys):
    from webapp import servir

    chamadas = {"n": 0}

    def rodada():
        chamadas["n"] += 1
        if chamadas["n"] == 1:
            raise RuntimeError("banco ocupado")

    class Parar(Exception):
        pass

    esperas = []

    def dormir(segundos):
        esperas.append(segundos)
        if len(esperas) >= 3:       # atraso inicial + 2 intervalos
            raise Parar()

    monkeypatch.setattr(servir, "_rodada_habitualidade", rodada)
    monkeypatch.setattr(servir.time, "sleep", dormir)

    with pytest.raises(Parar):
        servir._loop_sincronizacao_habitualidade()

    assert chamadas["n"] == 2       # depois do erro, a rodada seguinte aconteceu
    saida = capsys.readouterr()
    assert "Rodada falhou inteira" in saida.out
    assert "banco ocupado" in saida.err


def test_rodada_avisa_quando_comeca_e_quando_termina(monkeypatch, capsys):
    from domain.clube_tiro import sincronizar_habitualidade as sh
    from integracoes import config
    from webapp import servir

    monkeypatch.setattr(config, "shooting_house_ativo", lambda: True)
    monkeypatch.setattr("core.motor_empresas.listar_empresas",
                        lambda: [{"empresa_id": "EMP-000001"}])
    monkeypatch.setattr(sh, "sincronizar", lambda empresa_id, limite, **kw: {
        "lista": {"erro": "HTTP 502", "total": 0}, "modalidades": {},
        "habitualidade": {"consultados": 150, "falhas": 0, "sem_participacao": 0}})

    servir._rodada_habitualidade()

    saida = capsys.readouterr().out
    assert "Rodada iniciada." in saida
    assert "Rodada terminada em" in saida
    assert "a lista de filiados não veio -- HTTP 502" in saida
    assert "consultada em 150" in saida


# --------------------------------------------------------------------
# Migração (banco de produção já em uso, sem a coluna)
# --------------------------------------------------------------------

def test_migracao_cria_a_coluna_uma_vez_e_nao_quebra_banco_vazio(dominio):
    from domain.clube_tiro.db.migrar_tentativa_sincronizacao import migrar

    con = sqlite3.connect(dominio)
    con.execute("ALTER TABLE filiado DROP COLUMN sincronizacao_tentativa_em")
    con.commit(); con.close()

    assert migrar() == {"coluna_criada": True}
    assert migrar() == {"coluna_criada": False}      # idempotente


def test_migracao_em_banco_sem_tabela_filiado_pula_sem_derrubar(tmp_path, monkeypatch):
    from domain.clube_tiro.db.migrar_tentativa_sincronizacao import migrar

    monkeypatch.setattr(motor_filiados, "DOMAIN_DB", str(tmp_path / "vazio.db"))

    assert migrar() == {"coluna_criada": False}


# --------------------------------------------------------------------
# Limite de chamadas (HTTP 429): a causa real de a lista não vir
# --------------------------------------------------------------------

class _Resposta:
    def __init__(self, status, corpo=None, cabecalhos=None):
        self.status_code = status
        self._corpo = corpo or {}
        self.headers = cabecalhos or {}
        self.ok = 200 <= status < 300
        self.is_redirect = False
        self.is_permanent_redirect = False

    def json(self):
        return self._corpo


def test_429_vira_excecao_propria_com_o_retry_after(monkeypatch):
    from integracoes import shooting_house as sh

    monkeypatch.setattr(sh.requests, "get",
                        lambda *a, **k: _Resposta(429, cabecalhos={"Retry-After": "12"}))

    with pytest.raises(sh.ShootingHouseLimiteExcedido) as erro:
        sh._chamar_api("/qualquer")

    assert erro.value.espera == 12
    assert isinstance(erro.value, ShootingHouseIndisponivel)   # quem já trata "não sei" continua tratando
    assert "429" in str(erro.value)


def test_pagina_da_lista_que_leva_429_espera_e_tenta_de_novo(monkeypatch):
    from integracoes import shooting_house as sh

    respostas = iter([_Resposta(429), _Resposta(200, {"data": [], "meta": {"pagination": {
        "current_page": 1, "total_pages": 1}}})])
    esperas = []
    monkeypatch.setattr(sh.requests, "get", lambda *a, **k: next(respostas))
    monkeypatch.setattr(sh.time, "sleep", esperas.append)

    assert sh._listar_por_status(ativos=True) == []
    assert esperas == [sh.ESPERA_PADRAO_429_SEGUNDOS]


def test_429_sem_fim_desiste_depois_das_tentativas(monkeypatch):
    from integracoes import shooting_house as sh

    chamadas = []
    monkeypatch.setattr(sh.requests, "get",
                        lambda *a, **k: chamadas.append(1) or _Resposta(429))
    monkeypatch.setattr(sh.time, "sleep", lambda s: None)

    with pytest.raises(sh.ShootingHouseLimiteExcedido):
        sh._listar_por_status(ativos=True)

    assert len(chamadas) == sh.TENTATIVAS_429


def test_espera_nunca_passa_do_teto():
    from integracoes import shooting_house as sh

    erro = sh.ShootingHouseLimiteExcedido("x", espera=3600)
    assert sh.segundos_de_espera_429(erro, 0) == sh.ESPERA_MAXIMA_429_SEGUNDOS


def test_rodada_para_no_limite_sem_marcar_ninguem_como_falha(dominio, monkeypatch):
    from integracoes import shooting_house as sh

    a, b, c = _ids(3)
    monkeypatch.setattr(sincronizar_habitualidade, "PAUSA_SEGUNDOS", 0)
    monkeypatch.setattr(sincronizar_habitualidade.time, "sleep", lambda s: None)

    def consulta(cpf):
        if cpf.endswith("2"):
            raise sh.ShootingHouseLimiteExcedido("429", espera=1)
        return {"habitualidades": {}}

    monkeypatch.setattr(sincronizar_habitualidade, "consultar_habitualidade", consulta)

    saida = sincronizar_habitualidade.sincronizar_habitualidades(EMPRESA_A, 10)

    assert saida["interrompida_por_limite"] is True
    assert saida["consultados"] == 1               # só o primeiro
    assert saida["falhas"] == 0                    # e ninguém virou "falha"
    assert motor_filiados.resumo_do_clube(EMPRESA_A)["com_erro"] == 0


# --------------------------------------------------------------------
# 429 na habitualidade: espera o que o servidor pediu e CONTINUA
# --------------------------------------------------------------------

def test_429_na_habitualidade_espera_e_a_rodada_continua(dominio, monkeypatch):
    from integracoes import shooting_house as sh

    a, b, c = _ids(3)
    esperas, avisos = [], []
    monkeypatch.setattr(sincronizar_habitualidade, "PAUSA_SEGUNDOS", 0)
    monkeypatch.setattr(sincronizar_habitualidade.time, "sleep", esperas.append)
    levou = {"n": 0}

    def consulta(cpf):
        if cpf.endswith("2") and levou["n"] < 2:     # a segunda pessoa leva 429 duas vezes
            levou["n"] += 1
            raise sh.ShootingHouseLimiteExcedido("429", espera=7)
        return {"habitualidades": {}}

    monkeypatch.setattr(sincronizar_habitualidade, "consultar_habitualidade", consulta)

    saida = sincronizar_habitualidade.sincronizar_habitualidades(EMPRESA_A, 10, avisos.append)

    assert saida["interrompida_por_limite"] is False
    assert saida["consultados"] == 3                  # ninguém ficou para trás
    assert saida["esperou_segundos"] == 14
    assert [e for e in esperas if e] == [7, 7]
    assert len(avisos) == 2 and "Retry-After 7" in avisos[0]


def test_aviso_do_429_nao_leva_cpf_nem_texto_da_api(dominio, monkeypatch):
    from integracoes import shooting_house as sh

    _ids(1)
    avisos = []
    monkeypatch.setattr(sincronizar_habitualidade, "PAUSA_SEGUNDOS", 0)
    monkeypatch.setattr(sincronizar_habitualidade.time, "sleep", lambda s: None)
    levou = {"n": 0}

    def consulta(cpf):
        if not levou["n"]:
            levou["n"] += 1
            raise sh.ShootingHouseLimiteExcedido(f"429 em /habitualities/{cpf}")
        return {"habitualidades": {}}

    monkeypatch.setattr(sincronizar_habitualidade, "consultar_habitualidade", consulta)
    sincronizar_habitualidade.sincronizar_habitualidades(EMPRESA_A, 10, avisos.append)

    assert avisos and "Retry-After não informado" in avisos[0]
    assert "habitualities" not in avisos[0]


def test_429_sem_fim_na_habitualidade_para_depois_das_tentativas(dominio, monkeypatch):
    from integracoes import shooting_house as sh

    _ids(2)
    chamadas = []
    monkeypatch.setattr(sincronizar_habitualidade, "PAUSA_SEGUNDOS", 0)
    monkeypatch.setattr(sincronizar_habitualidade.time, "sleep", lambda s: None)

    def consulta(cpf):
        chamadas.append(cpf)
        raise sh.ShootingHouseLimiteExcedido("429", espera=1)

    monkeypatch.setattr(sincronizar_habitualidade, "consultar_habitualidade", consulta)
    saida = sincronizar_habitualidade.sincronizar_habitualidades(EMPRESA_A, 10)

    assert saida["interrompida_por_limite"] is True
    assert len(chamadas) == sincronizar_habitualidade.TENTATIVAS_429_POR_CONSULTA
    assert saida["falhas"] == 0


def test_orcamento_de_espera_da_rodada_para_a_rodada(dominio, monkeypatch):
    from integracoes import shooting_house as sh

    _ids(3)
    monkeypatch.setattr(sincronizar_habitualidade, "PAUSA_SEGUNDOS", 0)
    monkeypatch.setattr(sincronizar_habitualidade.time, "sleep", lambda s: None)
    monkeypatch.setattr(sincronizar_habitualidade, "ORCAMENTO_ESPERA_RODADA_SEGUNDOS", 50)
    chamadas = []

    def consulta(cpf):
        chamadas.append(cpf)
        raise sh.ShootingHouseLimiteExcedido("429", espera=40)   # 2a espera estoura os 50s

    monkeypatch.setattr(sincronizar_habitualidade, "consultar_habitualidade", consulta)
    saida = sincronizar_habitualidade.sincronizar_habitualidades(EMPRESA_A, 10)

    assert saida["interrompida_por_limite"] is True
    assert len(chamadas) == 2


# --------------------------------------------------------------------
# Lista de filiados: uma vez por dia, e depois da habitualidade
# --------------------------------------------------------------------

def test_sem_lista_a_rodada_nao_chama_a_api_da_lista(dominio, monkeypatch):
    _ids(2)

    def lista_nao_deveria_ser_chamada(somente_ativos=False):
        raise AssertionError("a lista não devia ser consultada")

    monkeypatch.setattr(sincronizar_habitualidade, "listar_filiados", lista_nao_deveria_ser_chamada)
    monkeypatch.setattr(sincronizar_habitualidade, "sincronizar_modalidades",
                        lambda empresa_id: lista_nao_deveria_ser_chamada())
    monkeypatch.setattr(sincronizar_habitualidade, "consultar_habitualidade",
                        lambda cpf: {"habitualidades": {}})
    monkeypatch.setattr(sincronizar_habitualidade, "PAUSA_SEGUNDOS", 0)

    saida = sincronizar_habitualidade.sincronizar(EMPRESA_A, limite=10, com_lista=False)

    assert saida["lista"]["pulada"] is True and saida["lista"]["erro"] is None
    assert saida["habitualidade"]["consultados"] == 2


def test_habitualidade_vem_antes_da_lista(dominio, monkeypatch):
    _ids(1)
    ordem = []
    monkeypatch.setattr(sincronizar_habitualidade, "consultar_habitualidade",
                        lambda cpf: ordem.append("habitualidade") or {"habitualidades": {}})
    monkeypatch.setattr(sincronizar_habitualidade, "listar_filiados",
                        lambda somente_ativos=False: ordem.append("lista") or [])
    monkeypatch.setattr(sincronizar_habitualidade, "sincronizar_modalidades",
                        lambda empresa_id: {"erro": None})
    monkeypatch.setattr(sincronizar_habitualidade, "PAUSA_SEGUNDOS", 0)

    sincronizar_habitualidade.sincronizar(EMPRESA_A, limite=10)

    assert ordem == ["habitualidade", "lista"]


def test_servidor_so_pede_a_lista_uma_vez_por_dia(monkeypatch, capsys):
    from domain.clube_tiro import sincronizar_habitualidade as sh
    from integracoes import config
    from webapp import servir

    monkeypatch.setattr(config, "shooting_house_ativo", lambda: True)
    monkeypatch.setattr("core.motor_empresas.listar_empresas",
                        lambda: [{"empresa_id": "EMP-000001"}])
    monkeypatch.setattr(servir, "_ULTIMA_LISTA_OK", {})
    pedidos = []

    def falso(empresa_id, limite, com_lista, registrar):
        pedidos.append(com_lista)
        lista = ({"erro": None, "total": 5} if com_lista
                 else {"erro": None, "total": None, "pulada": True})
        return {"lista": lista, "modalidades": {},
                "habitualidade": {"consultados": 3, "falhas": 0, "esperou_segundos": 0}}

    monkeypatch.setattr(sh, "sincronizar", falso)

    servir._rodada_habitualidade()      # primeira do processo: traz a lista
    servir._rodada_habitualidade()      # 3h depois: só habitualidade
    servir._ULTIMA_LISTA_OK["EMP-000001"] -= 24 * 3600
    servir._rodada_habitualidade()      # passou um dia: lista de novo

    assert pedidos == [True, False, True]
    assert "não consultada nesta rodada" in capsys.readouterr().out


def test_lista_que_falhou_e_tentada_de_novo_na_rodada_seguinte(monkeypatch):
    from domain.clube_tiro import sincronizar_habitualidade as sh
    from integracoes import config
    from webapp import servir

    monkeypatch.setattr(config, "shooting_house_ativo", lambda: True)
    monkeypatch.setattr("core.motor_empresas.listar_empresas",
                        lambda: [{"empresa_id": "EMP-000001"}])
    monkeypatch.setattr(servir, "_ULTIMA_LISTA_OK", {})
    pedidos = []

    def falso(empresa_id, limite, com_lista, registrar):
        pedidos.append(com_lista)
        return {"lista": {"erro": "HTTP 429", "total": 0}, "modalidades": {},
                "habitualidade": {"consultados": 3, "falhas": 0}}

    monkeypatch.setattr(sh, "sincronizar", falso)
    servir._rodada_habitualidade()
    servir._rodada_habitualidade()

    assert pedidos == [True, True]       # falhou, então não conta como "feita hoje"

"""Sincroniza a lista de filiados e o retrato de habitualidade de cada um
a partir do Shooting House.

Por que existe: o Shooting House não avisa ninguém quando um atirador
lança habitualidade no tablet. Não há push, não há "lançamentos de hoje",
e a única leitura é por CPF, uma pessoa por vez. Então o jeito de manter
um panorama do clube é perguntar de tempos em tempos.

    # rodada normal (a que a Tarefa Agendada usa)
    .venv\\Scripts\\python.exe -m domain.clube_tiro.sincronizar_habitualidade

    # só atualizar a lista de filiados, sem tocar em habitualidade
    .venv\\Scripts\\python.exe -m domain.clube_tiro.sincronizar_habitualidade --somente-lista

    # quantas pessoas consultar nesta rodada (padrão: 150)
    .venv\\Scripts\\python.exe -m domain.clube_tiro.sincronizar_habitualidade --limite 50

O LIMITE é o ponto mais importante deste módulo. Um clube real tem mais
de 900 filiados ativos, e habitualidade se consulta um CPF por vez -- uma
varredura completa são 900+ chamadas. Cada rodada atende quem está há
mais tempo sem sincronizar, então rodando algumas vezes por dia todo
mundo é coberto sem despejar o clube inteiro na API de uma vez.

Ainda não se sabe se o Shooting House impõe limite de chamadas; enquanto
não se souber, PAUSA_SEGUNDOS espaça as consultas de propósito.

Nada aqui escreve no Shooting House -- ver
tests/test_shooting_house_somente_leitura.py.
"""
import argparse
import time
from datetime import datetime
from typing import Callable, Optional

from domain.clube_tiro import motor_filiados
from domain.clube_tiro.sincronizar_modalidades import (
    sincronizar as sincronizar_modalidades,
)
from integracoes.shooting_house import (
    ShootingHouseIndisponivel,
    ShootingHouseLimiteExcedido,
    consultar_habitualidade,
    listar_filiados,
    segundos_de_espera_429,
)

# Respiro entre consultas. Não é otimização, é educação com um serviço de
# terceiro que a gente não controla -- e o trabalho não tem pressa nenhuma.
PAUSA_SEGUNDOS = 0.5
LIMITE_PADRAO = 150


def sincronizar_lista(empresa_id: str) -> dict:
    """Espelha a lista de filiados. Não apaga ninguém: quem sai do clube
    volta como Inativo na próxima passagem completa, e apagar linha com
    histórico de sincronização atrás é perder informação sem ganho."""
    try:
        filiados = listar_filiados(somente_ativos=False)
    except ShootingHouseIndisponivel as e:
        return {"erro": str(e), "total": 0}

    for dados in filiados:
        motor_filiados.salvar_filiado(empresa_id, dados)
    return {"erro": None, "total": len(filiados)}


# Limite de chamadas (2026-12-15): em vez de desistir no segundo 429, a rodada
# espera o que o servidor pediu (Retry-After) e CONTINUA. Cada consulta tenta
# até TENTATIVAS_429_POR_CONSULTA vezes, e a rodada inteira tem um orçamento de
# espera: passou dele, a API está pedindo muito mais que um respiro, e a rodada
# para (quem faltou segue na frente da fila).
TENTATIVAS_429_POR_CONSULTA = 4
ORCAMENTO_ESPERA_RODADA_SEGUNDOS = 15 * 60


def _consultar_com_espera(cpf: str, espera_total: Optional[dict] = None,
                          registrar: Optional[Callable[[str], None]] = None) -> dict:
    """Uma consulta; no limite de chamadas (429) espera e tenta de novo.
    `espera_total` ({"segundos": n}) acumula quanto a rodada já esperou.
    O que vai para `registrar` é só número (Retry-After, espera): a mensagem
    de erro da API não entra, e CPF nenhum aparece."""
    espera_total = espera_total if espera_total is not None else {"segundos": 0}
    tentativa = 0
    while True:
        try:
            return consultar_habitualidade(cpf)
        except ShootingHouseLimiteExcedido as e:
            espera = segundos_de_espera_429(e, tentativa)
            ultima = tentativa + 1 >= TENTATIVAS_429_POR_CONSULTA
            if ultima or espera_total["segundos"] + espera > ORCAMENTO_ESPERA_RODADA_SEGUNDOS:
                raise
            if registrar:
                registrar(
                    "limite de chamadas (429): Retry-After "
                    f"{e.espera if e.espera else 'não informado'}; "
                    f"esperando {espera:.0f}s (tentativa {tentativa + 1} de "
                    f"{TENTATIVAS_429_POR_CONSULTA})."
                )
            time.sleep(espera)
            espera_total["segundos"] += espera
            tentativa += 1


def sincronizar_habitualidades(empresa_id: str, limite: int,
                               registrar: Optional[Callable[[str], None]] = None) -> dict:
    alvos = motor_filiados.proximos_a_sincronizar(empresa_id, limite)
    resultado = {"consultados": 0, "falhas": 0, "sem_participacao": 0,
                 "interrompida_por_limite": False, "esperou_segundos": 0}
    espera_total = {"segundos": 0}

    for indice, filiado in enumerate(alvos):
        if indice:
            time.sleep(PAUSA_SEGUNDOS)
        try:
            habitualidade = _consultar_com_espera(filiado["cpf"], espera_total, registrar)
        except ShootingHouseLimiteExcedido:
            # Limite de chamadas sem trégua (tentativas ou orçamento de espera
            # esgotados): a rodada PARA, e a pessoa NÃO é marcada como falha
            # (a falha dela seria a nossa pressa, não um problema dela). Quem
            # ainda não foi consultado continua na frente da fila.
            resultado["interrompida_por_limite"] = True
            break
        except ShootingHouseIndisponivel as e:
            # Falha de um não derruba a rodada: fica registrada na linha
            # dele e a pessoa vai para o fim da fila.
            motor_filiados.registrar_habitualidade(
                empresa_id, filiado["filiado_id"], None, None, erro=str(e)
            )
            resultado["falhas"] += 1
            continue

        participacoes, ultima = motor_filiados.contar_participacoes(habitualidade)
        # As datas vão junto: é delas que sai o gráfico de participações
        # por dia e por mês do Dashboard. Reescrevem por inteiro o que
        # essa pessoa tinha, nunca somam -- ver registrar_habitualidade.
        datas = motor_filiados.datas_participacao(habitualidade)
        motor_filiados.registrar_habitualidade(
            empresa_id, filiado["filiado_id"], participacoes, ultima, datas=datas
        )
        resultado["consultados"] += 1
        if participacoes == 0:
            resultado["sem_participacao"] += 1

    resultado["esperou_segundos"] = int(espera_total["segundos"])
    return resultado


def sincronizar(empresa_id: str, limite: int = LIMITE_PADRAO, somente_lista: bool = False,
                com_lista: bool = True,
                registrar: Optional[Callable[[str], None]] = None) -> dict:
    """`com_lista=False` pula a lista de filiados (e o catálogo de
    modalidades, que vai de carona nela): é o que a rodada de fundo usa na
    maior parte do dia (2026-12-15). A lista são dezenas de páginas em
    sequência, e foi logo depois dela que o Shooting House passou a recusar as
    consultas de habitualidade (429 depois de 6 consultas). Rodar a lista uma
    vez por dia, e a habitualidade sem ela, deixa as consultas com o limite
    inteiro. `lista["pulada"]` distingue "não consultei" de "consultei e
    veio vazia"."""
    if somente_lista:
        lista = sincronizar_lista(empresa_id)
        return {"lista": lista, "habitualidade": None,
                "modalidades": sincronizar_modalidades(empresa_id)}

    # Habitualidade ANTES da lista: a lista é a chamada mais pesada, e ela
    # não deve gastar o limite que as consultas por CPF vão precisar. Lista que
    # não veio NÃO impede a habitualidade (2026-12-15): as duas são chamadas
    # diferentes, e a rotação trabalha em cima de quem já está no banco.
    habitualidade = sincronizar_habitualidades(empresa_id, limite, registrar)
    if not com_lista:
        return {"lista": {"erro": None, "total": None, "pulada": True},
                "modalidades": {}, "habitualidade": habitualidade}
    lista = sincronizar_lista(empresa_id)
    # O catálogo de modalidades pega carona: é UMA chamada, sem CPF nenhum
    # envolvido. Falha dele não derruba a rodada -- a função devolve o erro
    # em vez de levantar.
    modalidades = sincronizar_modalidades(empresa_id)
    return {"lista": lista, "modalidades": modalidades, "habitualidade": habitualidade}


def main() -> int:
    parser = argparse.ArgumentParser(description="Sincroniza filiados e habitualidade.")
    parser.add_argument("--empresa", default=None, help="empresa_id (padrão: ERP_EMPRESA_ID do .env)")
    parser.add_argument("--limite", type=int, default=LIMITE_PADRAO,
                        help=f"quantas habitualidades consultar (padrão: {LIMITE_PADRAO})")
    parser.add_argument("--somente-lista", action="store_true",
                        help="só atualiza a lista de filiados")
    argumentos = parser.parse_args()

    from atendimento.config import EMPRESA_ID

    empresa_id = argumentos.empresa or EMPRESA_ID
    inicio = datetime.now()
    print(f"[{inicio:%d/%m/%Y %H:%M}] Sincronizando filiados da empresa {empresa_id}...")

    saida = sincronizar(empresa_id, argumentos.limite, argumentos.somente_lista)

    lista = saida["lista"]
    if lista["erro"]:
        print(f"FALHA ao listar filiados: {lista['erro']}")
        print("  (a habitualidade segue com a lista que já estava no banco)")
    else:
        print(f"  Filiados na lista: {lista['total']}")

    mod = saida.get("modalidades") or {}
    if mod.get("erro"):
        print(f"  Modalidades: falhou -- {mod['erro']}")
    else:
        print(f"  Modalidades: {mod.get('novas', 0)} nova(s), "
              f"{mod.get('atualizadas', 0)} atualizada(s), "
              f"{mod.get('desativadas', 0)} desativada(s)")

    hab = saida["habitualidade"]
    if hab is None:
        print("  Habitualidade: não consultada (--somente-lista).")
    else:
        print(f"  Habitualidade consultada: {hab['consultados']}")
        print(f"  Sem participação na janela: {hab['sem_participacao']}")
        print(f"  Falhas: {hab['falhas']}")

    print(f"  Levou {(datetime.now() - inicio).total_seconds():.0f}s.")
    # Código != 0 para a Tarefa Agendada registrar a falha da lista -- ela
    # roda sem console, então print() sozinho não deixaria rastro nenhum.
    return 1 if lista["erro"] else 0


if __name__ == "__main__":
    raise SystemExit(main())

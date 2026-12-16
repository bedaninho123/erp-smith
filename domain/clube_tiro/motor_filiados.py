"""Motor de Filiados: a lista de quem passou pelo clube, espelhada do
Shooting House, com o retrato de habitualidade de cada um.

Serve ao panorama do clube -- "quem está atrasado, e há quanto tempo".
NÃO serve para afirmar nada: os números aqui são uma cópia com data de
validade, e quem responde "sua habitualidade está em dia?" continua sendo
a consulta ao vivo (o Portal já faz isso). Ver o comentário da tabela
`filiado` em domain/clube_tiro/db/schema.sql.

Como o banco de Domínio é anexado, ele não passa pelas views do Core que
se filtram sozinhas: **todo WHERE aqui leva empresa_id escrito à mão.**
"""
import json
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Optional

from motor_ia.conexao import DOMAIN_DB

# Janela usada para contar participações. Doze meses corridos, contados
# de hoje para trás -- é a leitura mais conservadora de "a cada 12 meses"
# e a única que não depende de saber a data do CR de cada pessoa.
#
# É contagem, não veredito: o sistema NÃO diz se alguém cumpriu o mínimo
# legal. Isso depende do nível do CR (Decreto nº 11.615/2023, art. 35 --
# 8, ou 12+4, ou 20+6), e a API do Shooting House não expõe o nível de
# ninguém. Inventar um critério aqui poderia dizer a um atirador que ele
# está em dia quando não está, e isso custa o CR dele.
JANELA_MESES = 12

# Períodos que o atirador pode escolher no Portal (pedido do usuário,
# 2026-10-17). Lista controlada em código: o valor vem da URL, e qualquer
# coisa fora daqui volta para JANELA_MESES em vez de virar uma janela
# arbitrária. O panorama do clube e a sincronização continuam em 12.
PERIODOS_MESES = (6, 12, 24, 36)


def periodo_valido(valor) -> int:
    """Converte o que veio da requisição num dos PERIODOS_MESES; qualquer
    outra coisa (vazio, texto, 7, 120) vira JANELA_MESES."""
    try:
        meses = int(valor)
    except (TypeError, ValueError):
        return JANELA_MESES
    return meses if meses in PERIODOS_MESES else JANELA_MESES


def limite_janela(meses: int = JANELA_MESES, hoje=None):
    """Primeiro dia que ainda conta dentro da janela de `meses`. Mesma
    conta de dias que a janela de 12 meses sempre usou (365 * meses / 12),
    para 12 meses continuar dando exatamente o número de antes."""
    hoje = hoje or datetime.now().date()
    return hoje - timedelta(days=365 * meses // 12)

# Ordenações oferecidas na tela. Lista controlada em código, nunca texto
# vindo da requisição: `ORDER BY` não aceita parâmetro do SQLite, então o
# valor entra por interpolação -- e interpolar o que o navegador mandou
# seria injeção de SQL. Quem pedir uma chave que não está aqui recebe o
# padrão.
#
# "IS NULL" antes do campo é o que decide de que lado os vazios caem. Em
# SQLite, NULL ordena antes de tudo por padrão, e sem isso "quem nunca
# participou" apareceria misturado com "quem participou ontem".
ORDENACOES = {
    # Padrão: quem participou mais recentemente primeiro. Quem nunca
    # participou vai pro fim (é o que "mais atualizados" quer dizer).
    "recentes": "ultima_participacao IS NULL, ultima_participacao DESC",
    "antigos": "ultima_participacao IS NULL DESC, ultima_participacao ASC",
    # A ordenação original da tela: quem precisa de atenção primeiro.
    "atencao": (
        "participacoes_12m IS NULL DESC, participacoes_12m ASC, "
        "ultima_participacao ASC"
    ),
    "mais_participacoes": "participacoes_12m IS NULL, participacoes_12m DESC",
    "nome": "nome COLLATE NOCASE ASC",
    # Retrato mais velho primeiro -- útil pra saber se a sincronização
    # está dando conta do rodízio.
    "retrato_antigo": "sincronizado_em IS NULL DESC, sincronizado_em ASC",
    # Cobrança: a anuidade que vence primeiro (ou venceu há mais tempo) no
    # topo. Quem não tem data vai para o fim.
    "vencimento": "anuidade_validade IS NULL, anuidade_validade ASC",
}
ORDENACAO_PADRAO = "recentes"

# Filtro de anuidade para cobrança. Lista controlada, como as faixas: o valor
# vem do navegador. "vencida" = a DATA de validade já passou; "vence_N" =
# vence de hoje até daqui a N dias. Quem não tem data cadastrada não entra em
# nenhum dos dois: "não sei" não é "venceu" (e cobrar quem pode estar em dia
# seria o pior erro desta tela).
ANUIDADE_FILTROS = {"vencida": None, "vence_7": 7, "vence_15": 15, "vence_30": 30, "vence_60": 60}

try:
    _FUSO_BRASILIA = ZoneInfo("America/Sao_Paulo")
except ZoneInfoNotFoundError:
    _FUSO_BRASILIA = timezone(timedelta(hours=-3))


def _hoje_brasilia() -> date:
    """Hoje em Brasília: o servidor roda em UTC e às 21h o UTC já virou o dia."""
    return datetime.now(_FUSO_BRASILIA).date()


# Faixas de participação oferecidas como filtro. Também lista controlada:
# vira um trecho de SQL, então não pode vir do navegador.
FAIXAS_PARTICIPACAO = {
    "sem_nenhuma": "participacoes_12m = 0",
    "1_a_7": "participacoes_12m BETWEEN 1 AND 7",
    "8_a_11": "participacoes_12m BETWEEN 8 AND 11",
    "12_a_19": "participacoes_12m BETWEEN 12 AND 19",
    "20_ou_mais": "participacoes_12m >= 20",
    # Diferente de "sem nenhuma": aqui ninguém consultou, então não se
    # sabe. É a distinção que a tela inteira protege.
    "nao_consultado": "participacoes_12m IS NULL",
}


def _agora_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def conectar():
    con = sqlite3.connect(DOMAIN_DB)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout = 5000")
    return con


def _proximo_id(con) -> str:
    maior = con.execute(
        "SELECT MAX(CAST(SUBSTR(filiado_id, 5) AS INTEGER)) FROM filiado"
    ).fetchone()[0] or 0
    return f"FIL-{maior + 1:06d}"


def salvar_filiado(empresa_id: str, dados: dict) -> str:
    """Insere ou atualiza pelo par (empresa_id, cpf).

    Atualiza identificação E situação financeira -- nunca zera o retrato de
    habitualidade. Sincronizar a lista de filiados e sincronizar a
    habitualidade são rodadas separadas, e a primeira não pode apagar o
    trabalho da segunda.

    Os campos financeiros (2026-08-27) vêm na MESMA resposta da lista, e
    por isso entram aqui: a situação de anuidade do clube inteiro se
    atualiza numa rodada de `--somente-lista`, que são ~40 chamadas
    paginadas, sem consultar CPF nenhum um a um.
    """
    con = conectar()
    try:
        agora = _agora_iso()
        existente = con.execute(
            "SELECT filiado_id FROM filiado WHERE empresa_id = ? AND cpf = ?",
            (empresa_id, dados["cpf"]),
        ).fetchone()

        # Ordem única para os dois caminhos -- sem isto, acrescentar um
        # campo novo exige lembrar de mexer no INSERT e no UPDATE, e o dia
        # em que alguém lembrar de só um é o dia em que a coluna para de
        # atualizar em silêncio para quem já existe.
        financeiros = (
            dados.get("data_filiacao"), dados.get("tipo_filiado"),
            dados.get("anuidade_em_dia"), dados.get("anuidade_validade"),
            dados.get("financeiro_em_dia"), dados.get("cr_numero"),
            dados.get("cr_validade"), dados.get("cr_em_dia"),
            dados.get("tem_pedido_aberto"),
        )
        COLUNAS_FIN = (
            "data_filiacao", "tipo_filiado", "anuidade_em_dia", "anuidade_validade",
            "financeiro_em_dia", "cr_numero", "cr_validade", "cr_em_dia",
            "tem_pedido_aberto",
        )

        if existente:
            atribuicoes = ", ".join(f"{c} = ?" for c in COLUNAS_FIN)
            con.execute(
                "UPDATE filiado SET idatirador = ?, matricula = ?, nome = ?, "
                f"email = ?, status_filiacao = ?, {atribuicoes}, atualizado_em = ? "
                "WHERE filiado_id = ? AND empresa_id = ?",
                (dados.get("idatirador"), dados.get("matricula"), dados["nome"],
                 dados.get("email"), dados.get("status_filiacao"), *financeiros,
                 agora, existente["filiado_id"], empresa_id),
            )
            con.commit()
            return existente["filiado_id"]

        filiado_id = _proximo_id(con)
        colunas = ", ".join(COLUNAS_FIN)
        marcadores = ",".join("?" * len(COLUNAS_FIN))
        con.execute(
            "INSERT INTO filiado (filiado_id, empresa_id, idatirador, matricula, "
            f"nome, cpf, email, status_filiacao, {colunas}, criado_em, atualizado_em) "
            f"VALUES (?,?,?,?,?,?,?,?,{marcadores},?,?)",
            (filiado_id, empresa_id, dados.get("idatirador"), dados.get("matricula"),
             dados["nome"], dados["cpf"], dados.get("email"),
             dados.get("status_filiacao"), *financeiros, agora, agora),
        )
        con.commit()
        return filiado_id
    finally:
        con.close()


def registrar_habitualidade(
    empresa_id: str, filiado_id: str, participacoes: Optional[int],
    ultima_participacao: Optional[str], erro: Optional[str] = None,
    datas: Optional[list] = None,
) -> None:
    """Grava o retrato. `erro` preenchido significa que a consulta falhou
    -- e nesse caso os números anteriores NÃO são apagados: um retrato
    velho e datado vale mais que nenhum, desde que a tela mostre a data.

    `datas` REESCREVE a lista da pessoa por inteiro, nunca soma na que
    estava lá. É isso que faz o gráfico por dia se corrigir sozinho a
    cada passagem do rodízio (ver o comentário da coluna no schema);
    acumular duplicaria a mesma participação a cada sincronização.
    """
    con = conectar()
    try:
        agora = _agora_iso()
        # `atualizado_em` NÃO é mexido aqui (2026-12-15): ele passou a
        # significar só "a lista de filiados passou por esta linha pela
        # última vez", que é o que a tela mostra como "lista atualizada
        # em". Misturar as duas coisas fazia uma consulta de habitualidade
        # parecer atualização da lista.
        if erro:
            con.execute(
                "UPDATE filiado SET sincronizacao_erro = ?, "
                "sincronizacao_tentativa_em = ? "
                "WHERE filiado_id = ? AND empresa_id = ?",
                (erro, agora, filiado_id, empresa_id),
            )
        else:
            con.execute(
                "UPDATE filiado SET participacoes_12m = ?, ultima_participacao = ?, "
                "participacoes_datas = ?, sincronizado_em = ?, sincronizacao_erro = NULL, "
                "sincronizacao_tentativa_em = ? WHERE filiado_id = ? AND empresa_id = ?",
                (participacoes, ultima_participacao,
                 json.dumps(datas) if datas is not None else None,
                 agora, agora, filiado_id, empresa_id),
            )
        con.commit()
    finally:
        con.close()


def proximos_a_sincronizar(empresa_id: str, limite: int) -> list[dict]:
    """Quem foi tentado há mais tempo vem primeiro (nunca tentado antes de
    tudo). É o que faz uma rodada limitada rodar por todo mundo com o
    tempo, em vez de reprocessar sempre os mesmos.

    A ordem é pela última TENTATIVA, não pela última consulta bem
    sucedida: quem falha vai para o fim da fila e só volta na próxima
    volta do rodízio. Ordenando por `sincronizado_em`, uma pessoa que
    sempre falha nunca sai do começo e consome uma vaga de cada rodada
    (2026-12-15). Linhas anteriores a esta coluna caem em `sincronizado_em`."""
    con = conectar()
    try:
        linhas = con.execute(
            "SELECT filiado_id, cpf, nome FROM filiado "
            "WHERE empresa_id = ? AND status_filiacao = 'Ativo' "
            "ORDER BY COALESCE(sincronizacao_tentativa_em, sincronizado_em) IS NOT NULL, "
            "COALESCE(sincronizacao_tentativa_em, sincronizado_em) ASC LIMIT ?",
            (empresa_id, limite),
        ).fetchall()
        return [dict(l) for l in linhas]
    finally:
        con.close()


def contar_participacoes(habitualidade: dict, hoje=None,
                         meses: int = JANELA_MESES) -> tuple[int, Optional[str]]:
    """Conta participações dentro da janela e devolve a data da última.

    Conta em Python, nunca na IA -- data é aritmética. O formato de
    entrada é o normalizado por integracoes/shooting_house.py
    (dd/mm/aaaa, já sem a hora).
    """
    limite = limite_janela(meses, hoje)

    datas = []
    for grupo in (habitualidade.get("habitualidades") or {}).values():
        for evento in grupo.get("eventos", []):
            bruto = evento.get("data_participacao")
            if not bruto:
                continue
            try:
                datas.append(datetime.strptime(bruto, "%d/%m/%Y").date())
            except ValueError:
                # Data em formato inesperado não vira contagem errada:
                # é ignorada, e a divergência aparece no total.
                continue

    if not datas:
        return 0, None
    dentro = [d for d in datas if d >= limite]
    return len(dentro), max(datas).strftime("%Y-%m-%d")


def _e_treino(evento: dict) -> bool:
    """O campo `competicao` do Shooting House já decide isso -- não
    inventamos critério por modalidade. Num treino comum ele vem com o
    texto literal "TREINO"; numa prova, vem com o nome dela (ex.:
    "Copa Regional de Tiro Prático"). Dado simulado (integracoes/
    shooting_house.py) nunca preenche esse campo -- por isso None também
    conta como treino, senão todo evento de teste viraria "prova" sem
    nome nenhum."""
    competicao = (evento.get("competicao") or "").strip()
    return not competicao or competicao.upper() == "TREINO"


def e_treino(evento: dict) -> bool:
    """A mesma regra de `_e_treino`, para quem filtra eventos fora daqui
    (a folha do Portal que lista só os treinos ou só as provas). Uma regra
    só: se o Portal reimplementasse, a folha "só treinos" e o número
    "20 treinos" do cartão poderiam discordar."""
    return _e_treino(evento)


# Rótulo de evento que veio sem modalidade. Aparece na tabela por
# modalidade em vez de sumir: sumir faria a soma da tabela dar menos que o
# total de participações, e a pessoa acharia que faltou registro.
SEM_MODALIDADE = "Modalidade não informada"


def rotulo_modalidade(evento: dict) -> str:
    """O nome da modalidade como a tabela e o filtro da folha usam. O
    texto é o que o Shooting House manda (ex.: "Provas Nacionais",
    "Provas Especiais", que são modalidades do catálogo do clube) -- não
    classificamos nada: cada nome é uma linha."""
    return (evento.get("modalidade") or "").strip() or SEM_MODALIDADE


def contar_por_modalidade(habitualidade: dict, hoje=None,
                          periodos=PERIODOS_MESES) -> list[dict]:
    """Quantas participações a pessoa tem em cada modalidade, em cada um
    dos períodos que o Portal oferece (6, 12, 24 e 36 meses) -- pedido do
    usuário (2026-11-10): "quantas provas especiais, nacionais a pessoa
    tem em 6, 12, 24, 36 meses".

    Mesma janela de `contar_participacoes` (`limite_janela`), para a soma
    de uma coluna bater com o cartão "participações" daquele período.
    Conta em Python, nunca na IA.

    Devolve [{"modalidade": str, "contagens": {6: n, 12: n, ...}}], da
    modalidade mais frequente no maior período para a menos frequente."""
    limites = {meses: limite_janela(meses, hoje) for meses in periodos}
    contagens: dict[str, dict] = {}
    for grupo in (habitualidade.get("habitualidades") or {}).values():
        for evento in grupo.get("eventos", []):
            bruto = evento.get("data_participacao")
            if not bruto:
                continue
            try:
                data = datetime.strptime(bruto, "%d/%m/%Y").date()
            except ValueError:
                continue
            linha = contagens.setdefault(rotulo_modalidade(evento), {m: 0 for m in periodos})
            for meses, limite in limites.items():
                if data >= limite:
                    linha[meses] += 1

    maior = max(periodos)
    linhas = [
        {"modalidade": nome, "contagens": por_periodo}
        for nome, por_periodo in contagens.items()
        if any(por_periodo.values())
    ]
    linhas.sort(key=lambda l: (-l["contagens"][maior], l["modalidade"].lower()))
    return linhas


def contar_treinos_e_provas(habitualidade: dict, hoje=None,
                            meses: int = JANELA_MESES) -> dict:
    """Mesma janela de `contar_participacoes`, mas separando
    treino de prova em vez de só somar tudo -- pedido do usuário
    (2026-09-23): "tudo que é lançado como treino é treino, todas as
    outras são provas" (arma longa, arma curta, silhueta metálica...).
    Conta em Python, nunca na IA -- mesmo motivo de `contar_participacoes`."""
    limite = limite_janela(meses, hoje)

    treinos = provas = 0
    for grupo in (habitualidade.get("habitualidades") or {}).values():
        for evento in grupo.get("eventos", []):
            bruto = evento.get("data_participacao")
            if not bruto:
                continue
            try:
                data = datetime.strptime(bruto, "%d/%m/%Y").date()
            except ValueError:
                continue
            if data < limite:
                continue
            if _e_treino(evento):
                treinos += 1
            else:
                provas += 1
    return {"treinos": treinos, "provas": provas, "total": treinos + provas}


def datas_participacao(habitualidade: dict, hoje=None) -> list:
    """As datas das participações dentro da janela, em 'AAAA-MM-DD'.

    Função irmã de `contar_participacoes` de propósito, em vez de mudar o
    retorno daquela: ela é chamada em outros lugares e tem teste próprio,
    e trocar a assinatura de uma função de contagem para devolver mais
    coisa é como bugs entram em código que já funcionava.

    Devolve a lista COM repetição -- duas participações no mesmo dia são
    dois eventos, e é isso que o gráfico por dia precisa somar. Quem quer
    "em quantos dias distintos essa pessoa apareceu" usa set() em cima.
    """
    limite = limite_janela(JANELA_MESES, hoje)

    datas = []
    for grupo in (habitualidade.get("habitualidades") or {}).values():
        for evento in grupo.get("eventos", []):
            bruto = evento.get("data_participacao")
            if not bruto:
                continue
            try:
                data = datetime.strptime(bruto, "%d/%m/%Y").date()
            except ValueError:
                # Mesma escolha de contar_participacoes: data em formato
                # inesperado é ignorada, nunca vira data errada no gráfico.
                continue
            if data >= limite:
                datas.append(data.strftime("%Y-%m-%d"))
    return sorted(datas)


def listar_panorama(
    empresa_id: str,
    somente_ativos: bool = True,
    busca: Optional[str] = None,
    situacao: Optional[str] = None,
    faixa: Optional[str] = None,
    participou_de: Optional[str] = None,
    participou_ate: Optional[str] = None,
    ordenar_por: Optional[str] = None,
    anuidade: Optional[str] = None,
    hoje: Optional[date] = None,
) -> list[dict]:
    """O panorama do clube, com os filtros da tela.

    `anuidade` ('vencida', 'vence_7/15/30/60') filtra pela DATA de validade
    da anuidade, para a cobrança. Valor desconhecido é ignorado.

    `busca` casa com nome, CPF ou matrícula ao mesmo tempo -- mesmo padrão
    da tela de Clientes, uma caixa só em vez de um campo por coluna.

    `situacao` ('Ativo'/'Inativo'/None) substitui `somente_ativos` quando
    vem preenchida; `somente_ativos` continua existindo porque a rota e os
    testes antigos usam, e mudá-lo seria quebrar chamada de fora à toa.

    `participou_de`/`participou_ate` são ISO (YYYY-MM-DD) e comparam com
    `ultima_participacao`, que é guardada no mesmo formato -- comparação
    de texto funciona porque ISO ordena igual à data.
    """
    con = conectar()
    try:
        sql = (
            "SELECT filiado_id, nome, cpf, matricula, status_filiacao, "
            "participacoes_12m, ultima_participacao, sincronizado_em, "
            "sincronizacao_erro, anuidade_em_dia, anuidade_validade, cr_validade "
            "FROM filiado WHERE empresa_id = ?"
        )
        parametros = [empresa_id]

        if situacao in ("Ativo", "Inativo"):
            sql += " AND status_filiacao = ?"
            parametros.append(situacao)
        elif situacao is None and somente_ativos:
            sql += " AND status_filiacao = 'Ativo'"

        if faixa in FAIXAS_PARTICIPACAO:
            sql += f" AND {FAIXAS_PARTICIPACAO[faixa]}"

        if anuidade in ANUIDADE_FILTROS:
            dia = hoje or _hoje_brasilia()
            # SUBSTR: há datas guardadas com hora; só o dia vale.
            if anuidade == "vencida":
                sql += (" AND anuidade_validade IS NOT NULL"
                        " AND SUBSTR(anuidade_validade, 1, 10) < ?")
                parametros.append(dia.isoformat())
            else:
                limite = dia + timedelta(days=ANUIDADE_FILTROS[anuidade])
                sql += (" AND anuidade_validade IS NOT NULL"
                        " AND SUBSTR(anuidade_validade, 1, 10) BETWEEN ? AND ?")
                parametros += [dia.isoformat(), limite.isoformat()]

        # Quem nunca participou tem ultima_participacao NULL e some de
        # qualquer filtro por período -- o que é o certo: ele não
        # participou DENTRO do período pedido.
        if participou_de:
            sql += " AND ultima_participacao >= ?"
            parametros.append(participou_de)
        if participou_ate:
            sql += " AND ultima_participacao <= ?"
            parametros.append(participou_ate)

        # Cada PALAVRA vira uma condição, e todas precisam casar. Sem
        # isso, "felipe b" procurava esse texto como um bloco só e não
        # achava "Felipe de Moura Bedani" -- que é como nome de gente é
        # cadastrado de verdade, com preposição no meio.
        #
        # Palavras somam (AND) em vez de alternarem (OR) porque cada
        # palavra digitada é um pedaço a mais de certeza: quem escreve
        # "felipe b" quer estreitar, não alargar.
        for palavra in (busca or "").split():
            # Parênteses obrigatórios: sem eles o OR se espalharia por
            # cima do filtro de empresa, e a busca passaria a varrer o
            # banco inteiro (mesma armadilha já documentada em
            # webapp/app.py::clientes_lista).
            sql += " AND (nome LIKE ? OR cpf LIKE ? OR matricula LIKE ?)"
            curinga = f"%{palavra}%"
            # O CPF é guardado só com dígitos. Sem isto, digitar
            # "123.456.789-00" -- que é como a própria tela mostra --
            # não acharia ninguém.
            digitos = re.sub(r"\D", "", palavra)
            # Sem dígito nenhum na palavra, usar o texto cru é seguro:
            # ele não casa com uma coluna que só tem número. Trocar por
            # "%%" faria toda busca por nome devolver o clube inteiro.
            cpf_curinga = f"%{digitos}%" if digitos else curinga
            parametros += [curinga, cpf_curinga, curinga]

        ordem = ORDENACOES.get(ordenar_por or "", ORDENACOES[ORDENACAO_PADRAO])
        sql += f" ORDER BY {ordem}"
        return [dict(l) for l in con.execute(sql, parametros).fetchall()]
    finally:
        con.close()


def obter_por_cpf(empresa_id: str, cpf: Optional[str]) -> Optional[dict]:
    """O filiado com este CPF, ou None se a pessoa nunca passou pelo clube.

    É a ponte entre as duas populações: `core.cliente` (quem o despachante
    atende) e `dominio.filiado` (quem passou pelo clube). Não há FK ligando
    os dois -- são bancos diferentes -- então a ligação é feita aqui, pelo
    CPF, que é a única chave que os dois lados têm em comum.

    None é resposta normal, não erro: cliente do despachante que nunca foi
    filiado do clube é caso corriqueiro (transferência de arma, por
    exemplo)."""
    digitos = re.sub(r"\D", "", cpf or "")
    if len(digitos) != 11:
        return None
    con = conectar()
    try:
        linha = con.execute(
            "SELECT * FROM filiado WHERE empresa_id = ? AND cpf = ?",
            (empresa_id, digitos),
        ).fetchone()
        return dict(linha) if linha else None
    finally:
        con.close()


def cpfs_com_anuidade_bloqueada(empresa_id: str, cpfs, hoje) -> set:
    """Dos CPFs pedidos, quais estão sem os benefícios de sócio pela
    anuidade (domain/clube_tiro/regra_anuidade.py) -- é o que tira da
    vitrine do Marketplace os anúncios de quem passou da carência.

    Lê o RETRATO, e isso é de propósito: a vitrine mostra anúncios de
    várias pessoas, e consultar o Shooting House ao vivo para cada dono a
    cada tela aberta seria uma chamada por anúncio. O retrato do
    Financeiro vem de carona na lista do clube, 8x ao dia, então quem
    renovou volta para a vitrine em até umas 3h. Não é afirmação a
    ninguém: o dono não vê a vitrine nesse estado, e quem vê só deixa de
    ver um anúncio.

    Uma consulta só, com o lado pequeno (os donos de anúncio, não o clube
    inteiro)."""
    from domain.clube_tiro.regra_anuidade import situacao_anuidade

    digitos = sorted({re.sub(r"\D", "", c or "") for c in cpfs} - {""})
    if not digitos:
        return set()
    con = conectar()
    try:
        marcas = ",".join("?" * len(digitos))
        linhas = con.execute(
            f"SELECT cpf, anuidade_em_dia, anuidade_validade FROM filiado "
            f"WHERE empresa_id = ? AND cpf IN ({marcas})",
            (empresa_id, *digitos),
        ).fetchall()
    finally:
        con.close()
    return {
        l["cpf"] for l in linhas
        if situacao_anuidade(l["anuidade_em_dia"], l["anuidade_validade"], hoje)["bloqueia"]
    }


def localizar_ativo_por_cpf_ou_email(empresa_id: str, identificador: str) -> Optional[dict]:
    """Busca exata (nunca aproximada) por CPF ou e-mail, só entre
    filiados ATIVOS -- usada pelo login do Portal (portal/app.py) quando
    a pessoa ainda não é `cliente`, mas já é do clube (ex.: marketplace,
    2026-09-02). Mesmo padrão de busca exata de
    core/motor_portal_auth.py::localizar_cliente_por_cpf_ou_email, pelo
    mesmo motivo: aqui decide quem GANHA ACESSO, então não pode haver
    ambiguidade nem busca aproximada.

    Só ATIVO -- filiado inativo não ganha conta nova por essa porta (se
    já for cliente, continua entrando normalmente pelo caminho de
    sempre; isso aqui é só o caminho de ENTRADA nova)."""
    identificador = (identificador or "").strip()
    if not identificador:
        return None

    con = conectar()
    try:
        linha = None
        cpf_normalizado = re.sub(r"\D", "", identificador)
        if cpf_normalizado:
            linha = con.execute(
                "SELECT * FROM filiado WHERE empresa_id = ? AND cpf = ? AND status_filiacao = 'Ativo'",
                (empresa_id, cpf_normalizado),
            ).fetchone()
        if not linha and "@" in identificador:
            linha = con.execute(
                "SELECT * FROM filiado WHERE empresa_id = ? AND lower(email) = lower(?) "
                "AND status_filiacao = 'Ativo' AND email IS NOT NULL AND email != ''",
                (empresa_id, identificador),
            ).fetchone()
        return dict(linha) if linha else None
    finally:
        con.close()


def cpfs_de_filiados(empresa_id: str, somente_ativos: bool = False) -> set:
    """Só os CPFs, para marcar em lote quem é filiado sem uma consulta por
    linha. Usado ao montar a lista de clientes do despachante.

    O padrão inclui INATIVO de propósito: na lista de clientes, quem
    saiu do clube continua sendo alguém que passou por lá, e a etiqueta
    tem que aparecer. O Dashboard pede `somente_ativos=True` porque lá a
    pergunta é outra -- "de quem está no clube HOJE, quantos eu atendo?"
    -- e misturar ex-filiado afundaria o percentual sem motivo.
    """
    con = conectar()
    try:
        query = "SELECT cpf FROM filiado WHERE empresa_id = ?"
        if somente_ativos:
            query += " AND status_filiacao = 'Ativo'"
        return {l[0] for l in con.execute(query, (empresa_id,))}
    finally:
        con.close()


DIAS_RETRATO_ATRASADO = 3


def resumo_do_clube(empresa_id: str, agora: Optional[datetime] = None) -> dict:
    """Números de cabeçalho da tela.

    `mais_antigo` e `mais_recente` dizem o quanto o panorama pode estar
    velho -- e os dois precisam aparecer: só o mais antigo é puxado para
    baixo por poucas pessoas que sempre falham, e escondia que o resto do
    clube estava em dia (ou o contrário). `atrasados` conta quem está sem
    retrato há mais de DIAS_RETRATO_ATRASADO dias (inclui nunca consultado),
    `com_erro` quem falhou na última tentativa, `lista_atualizada_em` é a
    última vez que a lista de filiados chegou (é daí que sai o número de
    filiados ativos)."""
    agora = agora or datetime.now(timezone.utc)
    corte = (agora - timedelta(days=DIAS_RETRATO_ATRASADO)).strftime("%Y-%m-%dT%H:%M:%SZ")
    con = conectar()
    try:
        linha = con.execute(
            "SELECT COUNT(*) AS total, "
            "SUM(CASE WHEN participacoes_12m IS NULL THEN 1 ELSE 0 END) AS sem_dado, "
            "SUM(CASE WHEN participacoes_12m = 0 THEN 1 ELSE 0 END) AS sem_participacao, "
            "SUM(CASE WHEN sincronizado_em IS NULL OR sincronizado_em < ? THEN 1 ELSE 0 END) "
            "AS atrasados, "
            "SUM(CASE WHEN sincronizacao_erro IS NOT NULL THEN 1 ELSE 0 END) AS com_erro, "
            "MIN(sincronizado_em) AS mais_antigo, MAX(sincronizado_em) AS mais_recente "
            "FROM filiado WHERE empresa_id = ? AND status_filiacao = 'Ativo'",
            (corte, empresa_id),
        ).fetchone()
        resumo = dict(linha)
        for chave in ("sem_dado", "sem_participacao", "atrasados", "com_erro"):
            resumo[chave] = resumo[chave] or 0
        resumo["lista_atualizada_em"] = con.execute(
            "SELECT MAX(atualizado_em) FROM filiado WHERE empresa_id = ?",
            (empresa_id,),
        ).fetchone()[0]
        # Os motivos mais comuns, para o painel dizer POR QUE falhou em vez
        # de só quantos. O texto já sai limpo de CPF e credencial.
        resumo["motivos_de_erro"] = [
            {"motivo": m["sincronizacao_erro"], "quantos": m["n"]}
            for m in con.execute(
                "SELECT sincronizacao_erro, COUNT(*) AS n FROM filiado "
                "WHERE empresa_id = ? AND status_filiacao = 'Ativo' "
                "AND sincronizacao_erro IS NOT NULL "
                "GROUP BY sincronizacao_erro ORDER BY n DESC LIMIT 3",
                (empresa_id,),
            ).fetchall()
        ]
        return resumo
    finally:
        con.close()

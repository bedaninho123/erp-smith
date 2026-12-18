"""Caixa: a comanda lançada no sistema, e o fechamento que sai dela.

Regras que vivem aqui, e nenhuma tela pode reimplementar:

- **O Gestor cadastra item novo** (nome, categoria, caixa, preço) pela
  aba Preços: categoria nova nasce junto com o primeiro item dela. Item
  que sai da lista fica desativado, nunca apagado: venda antiga ainda o
  cita pelo nome.
- **O preço vem do cadastro**, nunca de quem chama. Só item sem preço
  fixo (despachante, bar, provas) aceita valor digitado.
- **Cada item sabe de qual caixa é** (Associação ou Loja), e a venda só
  é aceita se o pagamento de CADA caixa bater com os itens dele. São duas
  empresas e duas maquininhas: um total único que "fecha" com o dinheiro
  na empresa errada é o erro que a planilha deixava passar.
- **Comanda aberta edita à vontade; paga, não.** Para corrigir, o Gestor
  reabre com motivo (fica na Auditoria). Nada é apagado: se cancela.
- **Desconto é da comanda** (valor em centavos ou porcentagem em
  centésimos: 500 = 5%). Com as duas empresas na mesma comanda, é
  dividido na proporção de cada uma (`ratear`). Fica quem deu.
- **A gaveta de dinheiro se move sozinha.** O Gestor diz quanto há nela
  agora (`definir_gaveta`); daí em diante o saldo é esse valor mais tudo
  que foi pago em dinheiro (em qualquer das duas empresas, é uma gaveta
  só). Nada é guardado: o saldo é sempre calculado, então cancelar ou
  reabrir uma venda o corrige sem ninguém lembrar.
- **Troco**: quando o cliente paga em dinheiro, a recepção informa quanto
  ele entregou; o troco é a diferença para o que foi vendido em dinheiro,
  gravado na venda. Sem valor informado, conta como valor exato. O troco
  não muda a venda nem o fechamento (venda é o que ficou), só mostra
  quanto dinheiro entrou e saiu da gaveta.
- **Dinheiro em centavos** (inteiro).
- **O dia é o local**, não o UTC (mesma armadilha de motor_tarefas).
"""
from datetime import date, datetime, timezone
from typing import Optional

from core import motor_log_administrativo
from core.conexao import conectar

CAIXAS = ("Loja", "Associação")

# chave gravada no banco -> rótulo de tela. As colunas são as da planilha.
FORMAS = {
    "dinheiro": "Dinheiro",
    "pix": "PIX",
    "debito": "Débito",
    "credito_vista": "Crédito à vista",
    "credito_parcelado": "Crédito parcelado",
}


class VendaInvalida(ValueError):
    pass


def hoje_local() -> str:
    return date.today().isoformat()


def _agora_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _agora_precisa() -> str:
    """Com microssegundo. A gaveta compara "veio antes ou depois de eu
    definir o valor", e dentro do mesmo segundo isso não se decide."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _proximo_id(con, tabela: str, coluna: str, prefixo: str) -> str:
    linha = con.execute(
        f"SELECT MAX(CAST(SUBSTR({coluna}, 5) AS INTEGER)) AS n FROM {tabela}"
    ).fetchone()
    return f"{prefixo}-{(linha['n'] or 0) + 1:06d}"


def _inteiro(valor, mensagem: str) -> int:
    # bool é subclasse de int, e float esconderia centavo quebrado
    if isinstance(valor, bool) or not isinstance(valor, int) or not 0 < valor <= 100_000_000:
        raise VendaInvalida(mensagem)
    return valor


def listar_itens(empresa_id: str) -> list[dict]:
    con = conectar(empresa_id)
    try:
        return [dict(r) for r in con.execute(
            "SELECT item_id, nome, categoria, caixa, preco, preco_socio FROM caixa_item "
            "WHERE empresa_id = ? AND ativo = 'Sim' ORDER BY ordem, nome", (empresa_id,),
        )]
    finally:
        con.close()


def atualizar_preco(empresa_id: str, item_id: str, preco, preco_socio) -> None:
    """None = sem preço fixo (digitado na hora). Venda já feita não muda:
    o valor é copiado para a linha dela."""
    for valor in (preco, preco_socio):
        if valor is not None:
            _inteiro(valor, "Preço inválido.")
    con = conectar(empresa_id)
    try:
        cursor = con.execute(
            "UPDATE caixa_item SET preco = ?, preco_socio = ? "
            "WHERE item_id = ? AND empresa_id = ?",
            (preco, preco_socio, item_id, empresa_id),
        )
        if not cursor.rowcount:
            raise VendaInvalida("Item não encontrado.")
        con.commit()
    finally:
        con.close()


def criar_item(
    empresa_id: str, nome, categoria, caixa, preco=None, preco_socio=None,
) -> str:
    nome = (nome or "").strip() if isinstance(nome, str) else ""
    categoria = (categoria or "").strip() if isinstance(categoria, str) else ""
    if not nome or len(nome) > 80:
        raise VendaInvalida("Informe o nome do item (até 80 letras).")
    if not categoria or len(categoria) > 40:
        raise VendaInvalida("Informe a categoria (até 40 letras).")
    if caixa not in CAIXAS:
        raise VendaInvalida("Escolha o caixa: Loja ou Associação.")
    for valor in (preco, preco_socio):
        if valor is not None:
            _inteiro(valor, "Preço inválido.")
    if preco is None and preco_socio is not None:
        raise VendaInvalida("Preço de sócio exige o preço normal.")
    con = conectar(empresa_id)
    try:
        con.execute("BEGIN IMMEDIATE")
        # Comparação no Python: o LOWER do SQLite não trata letra com acento
        # ("Água" e "água" passariam como itens diferentes).
        existentes = con.execute(
            "SELECT nome, categoria, ativo FROM caixa_item WHERE empresa_id = ?", (empresa_id,),
        ).fetchall()
        # Escreve a categoria como já está cadastrada, para "bar" e "Bar" não virarem duas.
        for r in existentes:
            if r["categoria"].casefold() == categoria.casefold():
                categoria = r["categoria"]
                break
        if any(r["ativo"] == "Sim" and r["categoria"] == categoria
               and r["nome"].casefold() == nome.casefold() for r in existentes):
            raise VendaInvalida(f"Já existe \"{nome}\" em {categoria}.")
        ordem = con.execute(
            "SELECT COALESCE(MAX(ordem), 0) + 1 AS n FROM caixa_item WHERE empresa_id = ?",
            (empresa_id,),
        ).fetchone()["n"]
        item_id = _proximo_id(con, "caixa_item", "item_id", "ITC")
        con.execute(
            "INSERT INTO caixa_item (item_id, empresa_id, nome, categoria, caixa, preco, "
            "preco_socio, ordem) VALUES (?,?,?,?,?,?,?,?)",
            (item_id, empresa_id, nome, categoria, caixa, preco, preco_socio, ordem),
        )
        con.commit()
        return item_id
    finally:
        con.close()


def remover_item(empresa_id: str, item_id: str) -> None:
    con = conectar(empresa_id)
    try:
        cursor = con.execute(
            "UPDATE caixa_item SET ativo = 'Não' WHERE item_id = ? AND empresa_id = ?",
            (item_id, empresa_id),
        )
        if not cursor.rowcount:
            raise VendaInvalida("Item não encontrado.")
        con.commit()
    finally:
        con.close()


def _dia_valido(dia: str) -> str:
    try:
        data = date.fromisoformat(dia)
    except (ValueError, TypeError):
        raise VendaInvalida("Data inválida.")
    if data > date.today():
        raise VendaInvalida("A data não pode ser no futuro.")
    return dia


def saldo_gaveta(empresa_id: str) -> Optional[dict]:
    """None = o Gestor ainda não disse quanto há na gaveta ("não sei" não
    é zero)."""
    con = conectar(empresa_id)
    try:
        return _saldo_gaveta(con, empresa_id)
    finally:
        con.close()


def _saldo_gaveta(con, empresa_id: str) -> Optional[dict]:
    base = con.execute(
        "SELECT * FROM caixa_gaveta WHERE empresa_id = ? ORDER BY gaveta_id DESC LIMIT 1",
        (empresa_id,),
    ).fetchone()
    if not base:
        return None
    vendas = con.execute(
        "SELECT COALESCE(SUM(p.valor), 0) AS n FROM caixa_pagamento p "
        "JOIN caixa_venda v ON v.venda_id = p.venda_id AND v.empresa_id = p.empresa_id "
        "WHERE p.empresa_id = ? AND p.forma = 'dinheiro' AND v.status = 'Paga' "
        "AND v.paga_em > ?", (empresa_id, base["desde"]),
    ).fetchone()["n"]
    troco = con.execute(
        "SELECT COALESCE(SUM(troco), 0) AS n FROM caixa_venda "
        "WHERE empresa_id = ? AND status = 'Paga' AND paga_em > ?", (empresa_id, base["desde"]),
    ).fetchone()["n"]
    return {
        "valor_inicial": base["valor_inicial"], "desde": base["desde"],
        "definido_por": base["definido_por"], "vendas_dinheiro": vendas,
        # Entrou o que o cliente entregou e saiu o troco: sobra a venda.
        "recebido": vendas + troco, "troco": troco,
        "saldo": base["valor_inicial"] + vendas,
    }


def definir_gaveta(empresa_id: str, valor, usuario: str) -> None:
    """Dinheiro que está na gaveta agora (pode ser zero). Serve para o
    fundo de troco e também para acertar depois de contar as notas: a
    conta recomeça daqui, e o saldo de antes fica registrado."""
    if isinstance(valor, bool) or not isinstance(valor, int) or not 0 <= valor <= 100_000_000:
        raise VendaInvalida("Valor inválido.")
    con = conectar(empresa_id)
    try:
        con.execute("BEGIN IMMEDIATE")
        antes = _saldo_gaveta(con, empresa_id)
        gaveta_id = _proximo_id(con, "caixa_gaveta", "gaveta_id", "GAV")
        con.execute(
            "INSERT INTO caixa_gaveta (gaveta_id, empresa_id, valor_inicial, desde, definido_por, "
            "saldo_anterior) VALUES (?,?,?,?,?,?)",
            (gaveta_id, empresa_id, valor, _agora_precisa(), usuario, antes["saldo"] if antes else None),
        )
        motor_log_administrativo.registrar(
            con, empresa_id, "CAIXA_GAVETA_DEFINIDA", gaveta_id,
            "Dinheiro da gaveta definido",
            _reais(antes["saldo"]) if antes else None, _reais(valor), usuario,
        )
        con.commit()
    finally:
        con.close()


def _carregar(con, empresa_id: str, venda_id: str, versao=None) -> dict:
    venda = con.execute(
        "SELECT * FROM caixa_venda WHERE venda_id = ? AND empresa_id = ?",
        (venda_id, empresa_id),
    ).fetchone()
    if not venda:
        raise VendaInvalida("Comanda não encontrada.")
    # Dois computadores na mesma comanda: quem salvar por último com a
    # tela velha apagaria o que o outro lançou.
    if versao is not None and venda["versao"] != versao:
        raise VendaInvalida("Esta comanda mudou em outro computador. Abra de novo.")
    return dict(venda)


def _exigir_status(venda: dict, status: str) -> None:
    if venda["status"] != status:
        raise VendaInvalida(f"A comanda está {venda['status'].lower()}.")


def calcular_desconto(subtotal: int, tipo: Optional[str], valor) -> int:
    if not tipo:
        return 0
    if tipo not in ("valor", "percentual"):
        raise VendaInvalida("Tipo de desconto inválido.")
    valor = _inteiro(valor, "Desconto inválido.")
    if tipo == "percentual":
        if valor > 10_000:
            raise VendaInvalida("O desconto não pode passar de 100%.")
        return (subtotal * valor + 5_000) // 10_000
    if valor > subtotal:
        raise VendaInvalida("O desconto é maior que o total da comanda.")
    return valor


def ratear(subtotais: dict, desconto: int) -> dict:
    """Quanto cada caixa recebe depois do desconto. A sobra de centavo vai
    para o maior, para a soma bater exata. A tela repete esta conta."""
    total = sum(subtotais.values())
    if not total:
        return dict(subtotais)
    partes = {c: desconto * v // total for c, v in subtotais.items()}
    partes[max(subtotais, key=subtotais.get)] += desconto - sum(partes.values())
    return {c: v - partes[c] for c, v in subtotais.items()}


def salvar_comanda(
    empresa_id: str, itens: list, usuario: str, venda_id: Optional[str] = None,
    cliente_nome: Optional[str] = None,
    socio: bool = False, versao: Optional[int] = None,
    desconto_tipo: Optional[str] = None, desconto_valor: Optional[int] = None,
) -> str:
    """Abre uma comanda (venda_id vazio) ou troca o conteúdo de uma aberta.
    itens: [{item_id, quantidade, valor_unitario?}] -- a lista inteira."""
    cliente_nome = (cliente_nome or "").strip() or None
    marcado = "Sim" if socio else "Não"

    con = conectar(empresa_id)
    try:
        # Trava a escrita antes de ler o próximo número: duas comandas ao
        # mesmo tempo pegariam o mesmo id.
        con.execute("BEGIN IMMEDIATE")
        precos_antigos = {}
        venda = None
        if venda_id:
            venda = _carregar(con, empresa_id, venda_id, versao)
            _exigir_status(venda, "Aberta")
            # Quem já está na comanda mantém o preço de quando entrou,
            # a não ser que a marca de sócio mude.
            if venda["socio"] == marcado:
                precos_antigos = {r["item_id"]: r["valor_unitario"] for r in con.execute(
                    "SELECT item_id, valor_unitario FROM caixa_venda_item "
                    "WHERE venda_id = ? AND empresa_id = ?", (venda_id, empresa_id))}
        linhas = []
        for pedido in itens:
            item = con.execute(
                "SELECT * FROM caixa_item WHERE item_id = ? AND empresa_id = ?",
                (pedido.get("item_id"), empresa_id),
            ).fetchone()
            if not item or (item["ativo"] != "Sim" and item["item_id"] not in precos_antigos):
                raise VendaInvalida("Item não encontrado no cadastro do caixa.")
            quantidade = _inteiro(pedido.get("quantidade"), f"Quantidade inválida: {item['nome']}.")
            if item["preco"] is None:
                unitario = _inteiro(pedido.get("valor_unitario"), f"Informe o valor: {item['nome']}.")
            elif item["item_id"] in precos_antigos:
                unitario = precos_antigos[item["item_id"]]
            elif socio and item["preco_socio"] is not None:
                unitario = item["preco_socio"]
            else:
                unitario = item["preco"]
            linhas.append((item, quantidade, unitario, quantidade * unitario))

        subtotal = sum(linha[3] for linha in linhas)
        desconto_tipo = desconto_tipo or None
        desconto = calcular_desconto(subtotal, desconto_tipo, desconto_valor)
        desconto_valor = desconto_valor if desconto_tipo else 0
        # Quem deu o desconto é quem mudou o desconto, não quem salvou depois.
        if not desconto_tipo:
            desconto_por = None
        elif venda and (venda["desconto_tipo"], venda["desconto_valor"]) == (desconto_tipo, desconto_valor):
            desconto_por = venda["desconto_por"]
        else:
            desconto_por = usuario
        total = subtotal - desconto
        dados_desconto = (desconto_tipo, desconto_valor, desconto, desconto_por)
        if venda_id:
            con.execute(
                "UPDATE caixa_venda SET cliente_nome = ?, socio = ?, total = ?, "
                "desconto_tipo = ?, desconto_valor = ?, desconto = ?, desconto_por = ?, "
                "versao = versao + 1 WHERE venda_id = ? AND empresa_id = ?",
                (cliente_nome, marcado, total, *dados_desconto, venda_id, empresa_id),
            )
            con.execute(
                "DELETE FROM caixa_venda_item WHERE venda_id = ? AND empresa_id = ?",
                (venda_id, empresa_id),
            )
        else:
            venda_id = _proximo_id(con, "caixa_venda", "venda_id", "VEN")
            # Numeração da empresa, seguida e sem repetir (cancelada também
            # gasta número, como no bloco de papel).
            comanda = str(con.execute(
                "SELECT COALESCE(MAX(CAST(comanda AS INTEGER)), 0) + 1 AS n "
                "FROM caixa_venda WHERE empresa_id = ?", (empresa_id,)).fetchone()["n"])
            con.execute(
                "INSERT INTO caixa_venda (venda_id, empresa_id, dia, comanda, cliente_nome, "
                "socio, total, desconto_tipo, desconto_valor, desconto, desconto_por, criado_em, "
                "criado_por) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (venda_id, empresa_id, hoje_local(), comanda, cliente_nome, marcado, total,
                 *dados_desconto, _agora_iso(), usuario),
            )
        for item, quantidade, unitario, valor in linhas:
            con.execute(
                "INSERT INTO caixa_venda_item (venda_id, empresa_id, item_id, nome, categoria, "
                "caixa, quantidade, valor_unitario, valor) VALUES (?,?,?,?,?,?,?,?,?)",
                (venda_id, empresa_id, item["item_id"], item["nome"], item["categoria"],
                 item["caixa"], quantidade, unitario, valor),
            )
        con.commit()
        return venda_id
    finally:
        con.close()


def pagar_comanda(
    empresa_id: str, venda_id: str, pagamentos: list, usuario: str,
    dia: Optional[str] = None, versao: Optional[int] = None,
    dinheiro_entregue=None,
) -> None:
    """pagamentos: [{caixa, forma, valor}]. A venda conta no dia em que foi
    paga; comanda reaberta para correção continua no dia original."""
    con = conectar(empresa_id)
    try:
        con.execute("BEGIN IMMEDIATE")
        venda = _carregar(con, empresa_id, venda_id, versao)
        _exigir_status(venda, "Aberta")
        devido = {c: 0 for c in CAIXAS}
        for r in con.execute(
            "SELECT caixa, valor FROM caixa_venda_item WHERE venda_id = ? AND empresa_id = ?",
            (venda_id, empresa_id),
        ):
            devido[r["caixa"]] += r["valor"]
        if not sum(devido.values()):
            raise VendaInvalida("A comanda está vazia.")
        devido = ratear(devido, venda["desconto"])
        pago = {c: 0 for c in CAIXAS}
        for p in pagamentos:
            if p.get("caixa") not in CAIXAS or p.get("forma") not in FORMAS:
                raise VendaInvalida("Forma de pagamento inválida.")
            pago[p["caixa"]] += _inteiro(p.get("valor"), "Valor de pagamento inválido.")
        for caixa in CAIXAS:
            if pago[caixa] != devido[caixa]:
                raise VendaInvalida(
                    f"Pagamento do caixa {caixa} não confere: o valor a receber é "
                    f"{_reais(devido[caixa])} e o pagamento informado é {_reais(pago[caixa])}."
                )
        em_dinheiro = sum(p["valor"] for p in pagamentos if p["forma"] == "dinheiro")
        entregue, troco = None, 0
        if em_dinheiro and dinheiro_entregue not in (None, ""):
            entregue = _inteiro(dinheiro_entregue, "Dinheiro entregue inválido.")
            if entregue < em_dinheiro:
                raise VendaInvalida(
                    f"O cliente entregou {_reais(entregue)}, menos que os {_reais(em_dinheiro)} em dinheiro.")
            troco = entregue - em_dinheiro
        for p in pagamentos:
            con.execute(
                "INSERT INTO caixa_pagamento (venda_id, empresa_id, caixa, forma, valor) "
                "VALUES (?,?,?,?,?)",
                (venda_id, empresa_id, p["caixa"], p["forma"], p["valor"]),
            )
        if venda["paga_em"]:
            novo_dia = venda["dia"]
        else:
            novo_dia = _dia_valido((dia or "").strip() or hoje_local())
        con.execute(
            "UPDATE caixa_venda SET status = 'Paga', dia = ?, paga_em = ?, paga_por = ?, "
            "dinheiro_entregue = ?, troco = ?, versao = versao + 1 WHERE venda_id = ? AND empresa_id = ?",
            (novo_dia, _agora_precisa(), usuario, entregue, troco, venda_id, empresa_id),
        )
        con.commit()
    finally:
        con.close()


def reabrir_comanda(empresa_id: str, venda_id: str, motivo: str, usuario: str) -> None:
    """Para corrigir venda já paga. Os pagamentos saem (serão lançados de
    novo) e ficam registrados na Auditoria, com o motivo."""
    motivo = (motivo or "").strip()
    if not motivo:
        raise VendaInvalida("Informe o motivo da correção.")
    con = conectar(empresa_id)
    try:
        con.execute("BEGIN IMMEDIATE")
        venda = _carregar(con, empresa_id, venda_id)
        _exigir_status(venda, "Paga")
        antes = "; ".join(
            f"{r['caixa']} {FORMAS[r['forma']]} {_reais(r['valor'])}" for r in con.execute(
                "SELECT caixa, forma, valor FROM caixa_pagamento "
                "WHERE venda_id = ? AND empresa_id = ?", (venda_id, empresa_id)))
        motor_log_administrativo.registrar(
            con, empresa_id, "CAIXA_COMANDA_REABERTA", venda_id,
            f"Comanda {venda['comanda']} reaberta: {motivo}",
            f"{_reais(venda['total'])} ({antes})", None, usuario,
        )
        con.execute(
            "DELETE FROM caixa_pagamento WHERE venda_id = ? AND empresa_id = ?",
            (venda_id, empresa_id),
        )
        con.execute(
            "UPDATE caixa_venda SET status = 'Aberta', dinheiro_entregue = NULL, troco = 0, "
            "versao = versao + 1 "
            "WHERE venda_id = ? AND empresa_id = ?", (venda_id, empresa_id),
        )
        con.commit()
    finally:
        con.close()


def _reais(centavos: int) -> str:
    texto = f"{centavos / 100:,.2f}"
    return "R$ " + texto.replace(",", "#").replace(".", ",").replace("#", ".")


def cancelar_venda(
    empresa_id: str, venda_id: str, motivo: str, cancelada_por: str, gestor: bool = True,
) -> None:
    """A recepção só descarta comanda aberta e ainda vazia (aberta por
    engano). O resto é do Gestor."""
    motivo = (motivo or "").strip()
    con = conectar(empresa_id)
    try:
        con.execute("BEGIN IMMEDIATE")
        venda = _carregar(con, empresa_id, venda_id)
        if venda["status"] == "Cancelada":
            raise VendaInvalida("A comanda já está cancelada.")
        vazia = venda["status"] == "Aberta" and not venda["paga_em"] and not con.execute(
            "SELECT 1 FROM caixa_venda_item WHERE venda_id = ? AND empresa_id = ?",
            (venda_id, empresa_id),
        ).fetchone()
        if not gestor and not vazia:
            raise VendaInvalida("Só o Gestor cancela comanda com itens.")
        if not motivo and not vazia:
            raise VendaInvalida("Informe o motivo do cancelamento.")
        con.execute(
            "UPDATE caixa_venda SET status = 'Cancelada', versao = versao + 1, cancelada_em = ?, "
            "cancelada_por = ?, motivo_cancelamento = ? WHERE venda_id = ? AND empresa_id = ?",
            (_agora_iso(), cancelada_por, motivo or "Aberta por engano", venda_id, empresa_id),
        )
        con.commit()
    finally:
        con.close()


def _ler_comandas(empresa_id: str, filtro: str, args: tuple) -> list[dict]:
    """Comandas com itens e pagamentos. O filtro é texto fixo deste módulo."""
    con = conectar(empresa_id)
    try:
        filtro = f"v.empresa_id = ? AND {filtro}"
        args = (empresa_id, *args)
        vendas = [dict(r) for r in con.execute(
            f"SELECT v.* FROM caixa_venda v WHERE {filtro} ORDER BY v.dia DESC, v.venda_id DESC", args)]
        por_venda = {v["venda_id"]: v for v in vendas}
        for v in vendas:
            v["itens"], v["pagamentos"] = [], []
        for tabela, chave in (("caixa_venda_item", "itens"), ("caixa_pagamento", "pagamentos")):
            for r in con.execute(
                f"SELECT x.* FROM {tabela} x JOIN caixa_venda v ON v.venda_id = x.venda_id "
                f"AND v.empresa_id = x.empresa_id WHERE {filtro}", args):
                por_venda[r["venda_id"]][chave].append(dict(r))
        return vendas
    finally:
        con.close()


def listar_abertas(empresa_id: str) -> list[dict]:
    """De qualquer dia: comanda esquecida ontem não pode sumir da tela."""
    return _ler_comandas(empresa_id, "v.status = 'Aberta'", ())


def obter_comanda(empresa_id: str, venda_id: str) -> dict:
    achadas = _ler_comandas(empresa_id, "v.venda_id = ?", (venda_id,))
    if not achadas:
        raise VendaInvalida("Comanda não encontrada.")
    return achadas[0]


def fechamento(empresa_id: str, inicio: str, fim: str) -> dict:
    """Tudo do período: por caixa e forma, por categoria, por item e a
    lista de comandas pagas e canceladas. Os totais saem das MESMAS linhas
    da lista, para o resumo nunca discordar do detalhe. Comanda aberta não
    entra: dinheiro que não foi recebido não é venda."""
    try:
        date.fromisoformat(inicio), date.fromisoformat(fim)
    except (ValueError, TypeError):
        raise VendaInvalida("Período inválido.")
    if inicio > fim:
        raise VendaInvalida("A data inicial é depois da final.")

    vendas = _ler_comandas(empresa_id, "v.status != 'Aberta' AND v.dia BETWEEN ? AND ?", (inicio, fim))
    caixas = {c: {"formas": {f: 0 for f in FORMAS}, "total": 0} for c in CAIXAS}
    categorias, produtos = {}, {}
    descontos = troco = 0
    for v in vendas:
        if v["status"] != "Paga":
            continue
        descontos += v["desconto"]
        troco += v["troco"]
        for p in v["pagamentos"]:
            caixas[p["caixa"]]["formas"][p["forma"]] += p["valor"]
            caixas[p["caixa"]]["total"] += p["valor"]
        for i in v["itens"]:
            chave = (i["caixa"], i["categoria"])
            categorias[chave] = categorias.get(chave, 0) + i["valor"]
            chave = (i["caixa"], i["categoria"], i["nome"])
            qtd, valor = produtos.get(chave, (0, 0))
            produtos[chave] = (qtd + i["quantidade"], valor + i["valor"])

    return {
        "inicio": inicio, "fim": fim,
        "total": sum(c["total"] for c in caixas.values()),
        "descontos": descontos,
        "troco": troco,
        "caixas": caixas,
        "categorias": [
            {"caixa": c, "categoria": cat, "valor": valor}
            for (c, cat), valor in sorted(categorias.items(), key=lambda kv: (kv[0][0], -kv[1]))
        ],
        "produtos": [
            {"caixa": c, "categoria": cat, "nome": nome, "quantidade": qtd, "valor": valor}
            for (c, cat, nome), (qtd, valor) in sorted(produtos.items(), key=lambda kv: (kv[0][0], kv[0][1], -kv[1][1]))
        ],
        "vendas": vendas,
    }

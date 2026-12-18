"""Itens e preços do Caixa: a comanda impressa do Smith (2026-12-17) mais as
linhas da planilha de entrada.

Só preenche empresa do domínio clube_tiro que ainda não tem NENHUM item:
depois disso o preço é do Gestor, mudado pela tela, e uma nova subida não
o desfaz.
"""
from core.conexao import conectar_admin

# (categoria, nome, caixa, preço, preço sócio) em centavos.
# None = sem preço fixo, a recepção digita o valor.
ITENS = [
    ("Pacote de tiros", "Espingarda cal. 12 (10 tiros)", "Loja", 18000, None),
    ("Pacote de tiros", "Carabina .22 semiautomática (50 tiros)", "Loja", 23000, None),
    ("Pacote de tiros", "Carabina Puma .38 (30 tiros)", "Loja", 26000, None),
    ("Pacote de tiros", "Revólver .38 (30 tiros)", "Loja", 26000, None),
    ("Pacote de tiros", "Pistola .380 (30 tiros)", "Loja", 26000, None),
    ("Pacote de tiros", "Pistola/Carabina CTT .40 (30 tiros)", "Loja", 29000, None),
    ("Pacote de tiros", "Pistola/Carabina CT 9 mm (30 tiros)", "Loja", 29000, None),
    ("Pacote de tiros", "Pistola .45 (25 tiros)", "Loja", 29000, None),
    ("Pacote de tiros", "Revólver .357 (25 tiros)", "Loja", 29000, None),
    ("Munição", "Munição cal. 12 (unidade)", "Loja", 1800, 1500),
    ("Munição", "Munição .22 (caixa com 50)", "Loja", 13000, 10750),
    ("Munição", "Munição .38 (unidade)", "Loja", 590, 490),
    ("Munição", "Munição .380 (unidade)", "Loja", 590, 490),
    ("Munição", "Munição .40 ou 9 mm (unidade)", "Loja", 640, 530),
    ("Munição", "Munição .45 ou .357 (unidade)", "Loja", 960, 800),
    ("Alvos", "Alvo papel/metálico", "Loja", 500, 450),
    ("Estande", "Aluguel do estande (1 hora)", "Loja", 9000, None),
    ("Provas e campeonatos", "Provas / campeonatos", "Loja", None, None),
    ("Despachante", "Despachante Exército", "Loja", None, None),
    ("Despachante", "Despachante PF", "Loja", None, None),
    ("Teste de tiro", "Teste de tiro (CR ou PF)", "Loja", None, None),
    ("Teste de tiro", "Teste de tiro (posse)", "Loja", None, None),
    ("Teste de tiro", "Teste de tiro (porte)", "Loja", None, None),
    ("Filiação", "Filiação", "Associação", None, None),
    ("Filiação", "Renovação", "Associação", None, None),
    ("Bar e loja", "Consumo na loja / área gourmet", "Loja", None, None),
    # Linhas da planilha de entrada que a comanda impressa não traz.
    ("Instrução de tiros", "Instrução de tiros", "Loja", None, None),
    ("Provas e campeonatos", "LINADE", "Loja", None, None),
    ("Vendas da loja", "Armas", "Loja", None, None),
    ("Vendas da loja", "Acessórios", "Loja", None, None),
    ("Vendas da loja", "Pólvora / espoleta", "Loja", None, None),
    ("Vendas da loja", "Vestuário", "Loja", None, None),
    ("Vendas da loja", "Munição nova", "Loja", None, None),
    ("Outros", "Outros", "Loja", None, None),
]


def semear() -> str:
    con = conectar_admin()
    try:
        con.execute("BEGIN IMMEDIATE")
        empresas = [r["empresa_id"] for r in con.execute(
            "SELECT empresa_id FROM empresa e WHERE dominio = 'clube_tiro' AND NOT EXISTS "
            "(SELECT 1 FROM caixa_item i WHERE i.empresa_id = e.empresa_id)")]
        n = con.execute(
            "SELECT MAX(CAST(SUBSTR(item_id, 5) AS INTEGER)) AS n FROM caixa_item"
        ).fetchone()["n"] or 0
        total = 0
        for empresa_id in empresas:
            for ordem, (categoria, nome, caixa, preco, socio) in enumerate(ITENS):
                n += 1
                total += 1
                con.execute(
                    "INSERT INTO caixa_item (item_id, empresa_id, nome, categoria, caixa, preco, "
                    "preco_socio, ordem) VALUES (?,?,?,?,?,?,?,?)",
                    (f"ITC-{n:06d}", empresa_id, nome, categoria, caixa, preco, socio, ordem),
                )
        con.commit()
        return f"{total} cadastrados" if total else "nada a fazer"
    finally:
        con.close()


if __name__ == "__main__":
    print(semear())

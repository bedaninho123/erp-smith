"""Cria as tabelas do Caixa no banco em uso. Idempotente (roda sozinha na
subida de produção, webapp/servir.py).

Dinheiro é sempre INTEIRO em centavos: soma de fração de real em ponto
flutuante erra um centavo, e caixa que não fecha por um centavo é caixa
que alguém vai conferir à mão de novo.

`caixa` diz de qual empresa é o dinheiro ('Associação' ou 'Loja'). São
duas empresas na vida real, mas um só inquilino do sistema: a mesma
recepção lança as duas na mesma comanda.
"""
from core.conexao import conectar_admin

TABELAS = """
CREATE TABLE IF NOT EXISTS caixa_item (
    item_id        TEXT PRIMARY KEY,
    empresa_id     TEXT NOT NULL REFERENCES empresa(empresa_id),
    nome           TEXT NOT NULL,
    categoria      TEXT NOT NULL,
    caixa          TEXT NOT NULL,
    preco          INTEGER,
    preco_socio    INTEGER,
    ordem          INTEGER NOT NULL DEFAULT 0,
    ativo          TEXT NOT NULL DEFAULT 'Sim'
);
CREATE TABLE IF NOT EXISTS caixa_venda (
    venda_id           TEXT PRIMARY KEY,
    empresa_id         TEXT NOT NULL REFERENCES empresa(empresa_id),
    status             TEXT NOT NULL DEFAULT 'Aberta',
    versao             INTEGER NOT NULL DEFAULT 1,
    dia                TEXT NOT NULL,
    comanda            TEXT,
    cliente_nome       TEXT,
    socio              TEXT NOT NULL DEFAULT 'Não',
    total              INTEGER NOT NULL DEFAULT 0,
    desconto_tipo      TEXT,
    desconto_valor     INTEGER NOT NULL DEFAULT 0,
    desconto           INTEGER NOT NULL DEFAULT 0,
    desconto_por       TEXT,
    dinheiro_entregue  INTEGER,
    troco              INTEGER NOT NULL DEFAULT 0,
    criado_em          TEXT NOT NULL,
    criado_por         TEXT NOT NULL,
    paga_em            TEXT,
    paga_por           TEXT,
    cancelada_em       TEXT,
    cancelada_por      TEXT,
    motivo_cancelamento TEXT
);
CREATE TABLE IF NOT EXISTS caixa_venda_item (
    venda_id       TEXT NOT NULL REFERENCES caixa_venda(venda_id),
    empresa_id     TEXT NOT NULL REFERENCES empresa(empresa_id),
    item_id        TEXT NOT NULL REFERENCES caixa_item(item_id),
    nome           TEXT NOT NULL,
    categoria      TEXT NOT NULL,
    caixa          TEXT NOT NULL,
    quantidade     INTEGER NOT NULL,
    valor_unitario INTEGER NOT NULL,
    valor          INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS caixa_pagamento (
    venda_id    TEXT NOT NULL REFERENCES caixa_venda(venda_id),
    empresa_id  TEXT NOT NULL REFERENCES empresa(empresa_id),
    caixa       TEXT NOT NULL,
    forma       TEXT NOT NULL,
    valor       INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS caixa_gaveta (
    gaveta_id       TEXT PRIMARY KEY,
    empresa_id      TEXT NOT NULL REFERENCES empresa(empresa_id),
    valor_inicial   INTEGER NOT NULL,
    desde           TEXT NOT NULL,
    definido_por    TEXT NOT NULL,
    saldo_anterior  INTEGER
);
CREATE INDEX IF NOT EXISTS idx_caixa_venda_dia ON caixa_venda(empresa_id, dia);
CREATE INDEX IF NOT EXISTS idx_caixa_venda_item ON caixa_venda_item(venda_id);
CREATE INDEX IF NOT EXISTS idx_caixa_pagamento ON caixa_pagamento(venda_id);
"""


def migrar() -> str:
    con = conectar_admin()
    try:
        existia = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'caixa_venda'"
        ).fetchone()
        con.executescript(TABELAS)
        # Tabela que já existia em produção sem as colunas do troco.
        colunas = {r[1] for r in con.execute("PRAGMA table_info(caixa_venda)")}
        novas = []
        for coluna, ddl in (("dinheiro_entregue", "INTEGER"), ("troco", "INTEGER NOT NULL DEFAULT 0")):
            if coluna not in colunas:
                con.execute(f"ALTER TABLE caixa_venda ADD COLUMN {coluna} {ddl}")
                novas.append(coluna)
        con.commit()
        if novas:
            return "colunas do troco criadas"
        return "nada a fazer" if existia else "tabelas do caixa criadas"
    finally:
        con.close()


if __name__ == "__main__":
    print(migrar())

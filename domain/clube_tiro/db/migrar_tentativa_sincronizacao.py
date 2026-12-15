"""Cria a coluna `filiado.sincronizacao_tentativa_em` num banco de Domínio
já em uso.

Ela guarda a última TENTATIVA de consultar a habitualidade da pessoa, com
ou sem sucesso, e é por ela que a fila do rodízio se ordena: quem falha
vai para o fim, em vez de ficar para sempre na frente ocupando uma das
150 vagas de toda rodada (2026-12-15).

A coluna nasce NULL, e a fila cai em `sincronizado_em` para essas linhas
-- então rodar a migração não muda a ordem de ninguém até a próxima
rodada. Idempotente. Roda sozinha na subida do painel em produção.

    .venv\\Scripts\\python.exe -m domain.clube_tiro.db.migrar_tentativa_sincronizacao
"""
from domain.clube_tiro.motor_filiados import conectar


def migrar() -> dict:
    con = conectar()
    try:
        colunas = [c[1] for c in con.execute("PRAGMA table_info(filiado)")]
        if not colunas:
            # Banco sem a tabela filiado: não é desta migração criá-la, e
            # derrubar a subida do painel por isso seria pior que pular.
            return {"coluna_criada": False}
        if "sincronizacao_tentativa_em" in colunas:
            return {"coluna_criada": False}
        con.execute("ALTER TABLE filiado ADD COLUMN sincronizacao_tentativa_em TEXT")
        con.commit()
        return {"coluna_criada": True}
    finally:
        con.close()


if __name__ == "__main__":
    print(migrar())

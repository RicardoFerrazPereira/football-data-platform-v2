
import logging
from pathlib import Path

import duckdb


# =====================================
# LOGGING
# =====================================

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)

logger = logging.getLogger(__name__)


# =====================================
# PATHS
# =====================================

PROJECT_ROOT = Path(__file__).resolve().parent.parent

PROCESSED_PATH = PROJECT_ROOT / "data" / "processed"
DATABASE_PATH = PROJECT_ROOT / "database" / "football.duckdb"
SQL_VIEWS_PATH = PROJECT_ROOT / "sql" / "views"

BACKUP_PATH = (
    PROJECT_ROOT
    / "backups"
    / "database"
    / "football_before_tables_migration_20261203.duckdb"
)


# =====================================
# EXPECTED OBJECTS
# =====================================

TABLES = {
    "matches": "matches.parquet",
    "teams": "teams.parquet",
    "players": "players.parquet",
    "lineups": "lineups.parquet",
    "statistics": "statistics.parquet",
    "player_statistics": "player_statistics.parquet",
}

# Ordem de criação das views.
# player_season_metrics depende de
# player_match_statistics.

VIEW_BUILD_ORDER = [
    "vw_vasco_matches",
    "vw_vasco_player_match_statistics",
    "vw_vasco_team_period_statistics",
    "vw_vasco_team_statistics",
    "vw_vasco_player_season_metrics",
]

# Ordem de remoção das views analíticas.
# A view dependente é removida antes da view
# da qual ela depende.

VIEW_DROP_ORDER = [
    "vw_vasco_player_season_metrics",
    "vw_vasco_player_match_statistics",
    "vw_vasco_matches",
    "vw_vasco_team_period_statistics",
    "vw_vasco_team_statistics",
]

BASE_VIEW_DROP_ORDER = [
    "matches",
    "teams",
    "players",
    "lineups",
    "statistics",
    "player_statistics",
]


# =====================================
# SQL HELPERS
# =====================================

def quote_identifier(identifier):
    """Protege identificadores SQL."""

    return '"' + identifier.replace('"', '""') + '"'


def quote_literal(value):
    """Protege valores literais SQL."""

    return "'" + str(value).replace("'", "''") + "'"


# =====================================
# PRE-FLIGHT VALIDATION
# =====================================

def validate_prerequisites():
    """
    Verifica os arquivos necessários antes
    de iniciar qualquer alteração no banco.
    """

    logger.info("Validando pré-requisitos...")

    if not DATABASE_PATH.exists():
        raise FileNotFoundError(
            f"Banco DuckDB não encontrado: {DATABASE_PATH}"
        )

    if not BACKUP_PATH.exists():
        raise FileNotFoundError(
            "Backup de segurança não encontrado. "
            "Migração cancelada:\n"
            f"{BACKUP_PATH}"
        )

    missing_files = []

    for table_name, file_name in TABLES.items():

        parquet_path = PROCESSED_PATH / file_name

        if not parquet_path.is_file():

            missing_files.append(str(parquet_path))

        else:

            logger.info(
                "Parquet encontrado: %s",
                parquet_path.name,
            )

    missing_sql = []

    for view_name in VIEW_BUILD_ORDER:

        sql_path = SQL_VIEWS_PATH / f"{view_name}.sql"

        if not sql_path.is_file():

            missing_sql.append(str(sql_path))

    if missing_files:
        raise FileNotFoundError(
            "Parquets ausentes:\n"
            + "\n".join(missing_files)
        )

    if missing_sql:
        raise FileNotFoundError(
            "Arquivos SQL ausentes:\n"
            + "\n".join(missing_sql)
        )

    logger.info("Pré-requisitos validados.")


# =====================================
# DATABASE STATE VALIDATION
# =====================================

def validate_current_objects(conn):
    """
    Confirma que o banco está no estado esperado:
    seis views-base e cinco views analíticas.
    """

    logger.info("Verificando objetos existentes...")

    rows = conn.execute("""
        SELECT table_name, table_type
        FROM information_schema.tables
        WHERE table_schema = 'main'
    """).fetchall()

    current_objects = {
        name: object_type
        for name, object_type in rows
    }

    expected_views = set(TABLES) | set(VIEW_BUILD_ORDER)

    mismatches = []

    for object_name in sorted(expected_views):

        object_type = current_objects.get(object_name)

        if object_type != "VIEW":

            mismatches.append(
                f"{object_name}: esperado VIEW, "
                f"encontrado {object_type}"
            )

    if mismatches:

        raise RuntimeError(
            "O banco não corresponde ao estado esperado. "
            "Nenhuma alteração foi realizada.\n"
            + "\n".join(mismatches)
        )

    logger.info(
        "Estado confirmado: 11 views encontradas."
    )


# =====================================
# DROP EXISTING VIEWS
# =====================================

def drop_existing_views(conn):
    """
    Remove as views analíticas primeiro
    e depois as seis views-base.
    """

    logger.info("Removendo views analíticas...")

    for view_name in VIEW_DROP_ORDER:

        conn.execute(
            f"DROP VIEW main.{quote_identifier(view_name)}"
        )

        logger.info("View removida: %s", view_name)

    logger.info("Removendo views-base...")

    for view_name in BASE_VIEW_DROP_ORDER:

        conn.execute(
            f"DROP VIEW main.{quote_identifier(view_name)}"
        )

        logger.info("View-base removida: %s", view_name)


# =====================================
# CREATE PHYSICAL TABLES
# =====================================

def build_tables(conn):
    """
    Cria as seis tabelas físicas
    a partir dos arquivos Parquet.
    """

    logger.info("Criando tabelas físicas...")

    for table_name, file_name in TABLES.items():

        parquet_path = PROCESSED_PATH / file_name

        query = f"""
            CREATE TABLE main.{quote_identifier(table_name)} AS
            SELECT *
            FROM read_parquet(
                {quote_literal(parquet_path.as_posix())}
            )
        """

        conn.execute(query)

        table_count = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM main.{quote_identifier(table_name)}
            """
        ).fetchone()[0]

        parquet_count = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM read_parquet(
                {quote_literal(parquet_path.as_posix())}
            )
            """
        ).fetchone()[0]

        if table_count != parquet_count:

            raise RuntimeError(
                f"Contagem divergente em '{table_name}': "
                f"tabela={table_count}, Parquet={parquet_count}"
            )

        logger.info(
            "Tabela '%s' criada: %s registros.",
            table_name,
            f"{table_count:,}",
        )


# =====================================
# CREATE ANALYTICAL VIEWS
# =====================================

def build_views(conn):
    """
    Executa os arquivos SQL na ordem
    correta de dependência.
    """

    logger.info("Reconstruindo views analíticas...")

    for view_name in VIEW_BUILD_ORDER:

        sql_path = SQL_VIEWS_PATH / f"{view_name}.sql"

        logger.info(
            "Executando arquivo: %s",
            sql_path.name,
        )

        sql = sql_path.read_text(
            encoding="utf-8"
        )

        conn.execute(sql)

        logger.info(
            "View criada: %s",
            view_name,
        )


# =====================================
# FINAL VALIDATION
# =====================================

def validate_migration(conn):
    """
    Valida os tipos dos objetos e executa
    consultas nas seis tabelas e cinco views.
    """

    logger.info("Validando migração...")

    rows = conn.execute("""
        SELECT table_name, table_type
        FROM information_schema.tables
        WHERE table_schema = 'main'
    """).fetchall()

    object_types = {
        name: object_type
        for name, object_type in rows
    }

    # Validar tabelas físicas

    for table_name in TABLES:

        if object_types.get(table_name) != "BASE TABLE":

            raise RuntimeError(
                f"'{table_name}' não é uma tabela física."
            )

        count = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM main.{quote_identifier(table_name)}
            """
        ).fetchone()[0]

        logger.info(
            "Tabela validada: %s (%s registros)",
            table_name,
            f"{count:,}",
        )

    # Validar views analíticas

    for view_name in VIEW_BUILD_ORDER:

        if object_types.get(view_name) != "VIEW":

            raise RuntimeError(
                f"'{view_name}' não foi criada como view."
            )

        count = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM main.{quote_identifier(view_name)}
            """
        ).fetchone()[0]

        logger.info(
            "View validada: %s (%s registros)",
            view_name,
            f"{count:,}",
        )

    logger.info("Todas as validações foram concluídas.")


# =====================================
# MAIN
# =====================================

def main():

    logger.info("=" * 60)
    logger.info("MIGRATION: BASE VIEWS TO PHYSICAL TABLES")
    logger.info("=" * 60)

    validate_prerequisites()

    conn = duckdb.connect(
        str(DATABASE_PATH)
    )

    transaction_started = False

    try:

        validate_current_objects(conn)

        logger.info("Iniciando transação...")

        conn.execute("BEGIN TRANSACTION")

        transaction_started = True

        drop_existing_views(conn)

        build_tables(conn)

        build_views(conn)

        validate_migration(conn)

        conn.execute("COMMIT")

        transaction_started = False

        logger.info("=" * 60)
        logger.info("MIGRAÇÃO CONCLUÍDA COM SUCESSO")
        logger.info("=" * 60)

    except Exception:

        if transaction_started:

            logger.exception(
                "Falha durante a migração. "
                "Executando ROLLBACK..."
            )

            try:

                conn.execute("ROLLBACK")

                logger.info(
                    "ROLLBACK concluído. "
                    "Estado anterior restaurado."
                )

            except Exception:

                logger.exception(
                    "Falha no ROLLBACK. "
                    "Preserve o backup e não execute "
                    "novas alterações no banco."
                )

        raise

    finally:

        conn.close()

        logger.info("Conexão DuckDB encerrada.")


# =====================================
# ENTRY POINT
# =====================================

if __name__ == "__main__":

    main()

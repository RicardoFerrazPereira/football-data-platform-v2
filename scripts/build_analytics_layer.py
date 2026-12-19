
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


# =====================================
# PARQUET TABLES
# =====================================

TABLES = {
    "matches": "matches.parquet",
    "teams": "teams.parquet",
    "players": "players.parquet",
    "lineups": "lineups.parquet",
    "statistics": "statistics.parquet",
    "player_statistics": "player_statistics.parquet",
}


# =====================================
# ANALYTICAL VIEWS
# =====================================

# A ordem respeita as dependências:
# primeiro as Views gerais e, depois,
# as Views específicas do Vasco.

VIEW_BUILD_ORDER = [
    # Views gerais
    "vw_matches",
    "vw_team_match",
    "vw_player_match_statistics",
    "vw_team_statistics",
    "vw_team_period_statistics",
    "vw_team_season_metrics",
    "vw_player_season_metrics",
    "vw_brasileirao_team_round",

    # Views específicas do Vasco
    "vw_vasco_matches",
    "vw_vasco_player_match_statistics",
    "vw_vasco_team_period_statistics",
    "vw_vasco_team_statistics",
    "vw_vasco_player_season_metrics",
]


# =====================================
# SQL HELPERS
# =====================================

def quote_identifier(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def quote_literal(value):
    return "'" + str(value).replace("'", "''") + "'"


# =====================================
# VALIDATE FILES
# =====================================

def validate_files():
    logger.info("Validando arquivos necessários...")

    missing_files = []

    for table_name, file_name in TABLES.items():
        file_path = PROCESSED_PATH / file_name

        if not file_path.exists():
            missing_files.append(str(file_path))
            logger.error(f"Parquet ausente: {file_path}")
        else:
            logger.info(f"Parquet encontrado: {file_name}")

    for view_name in VIEW_BUILD_ORDER:
        sql_file = SQL_VIEWS_PATH / f"{view_name}.sql"

        if not sql_file.exists():
            missing_files.append(str(sql_file))
            logger.error(f"SQL ausente: {sql_file}")
        else:
            logger.info(f"SQL encontrado: {sql_file.name}")

    if missing_files:
        raise FileNotFoundError(
            "Arquivos obrigatórios não encontrados:\n"
            + "\n".join(missing_files)
        )

    logger.info("Arquivos validados.")


# =====================================
# VALIDATE DATABASE OBJECTS
# =====================================

def validate_database_objects(conn):
    """
    Confirma que as seis estruturas-base são tabelas
    físicas e as treze estruturas analíticas são views.
    """

    logger.info("Validando estruturas existentes no DuckDB...")

    objects = conn.execute("""
        SELECT table_name, table_type
        FROM information_schema.tables
        WHERE table_schema = 'main'
    """).fetchall()

    object_types = {
        name: object_type
        for name, object_type in objects
    }

    errors = []

    for table_name in TABLES:
        actual_type = object_types.get(table_name)

        if actual_type != "BASE TABLE":
            errors.append(
                f"{table_name}: esperado BASE TABLE, "
                f"encontrado {actual_type}"
            )

    for view_name in VIEW_BUILD_ORDER:
        actual_type = object_types.get(view_name)

        if actual_type != "VIEW":
            errors.append(
                f"{view_name}: esperado VIEW, "
                f"encontrado {actual_type}"
            )

    if errors:
        raise RuntimeError(
            "Estruturas incompatíveis com a arquitetura esperada:\n"
            + "\n".join(errors)
        )

    logger.info(
        "As 19 estruturas estão com os tipos corretos "
        "(6 tabelas e 13 views)."
    )


# =====================================
# BUILD TABLES
# =====================================

def build_tables(conn):
    """
    Atualiza as tabelas físicas a partir dos Parquets,
    preservando os objetos e suas dependências.
    """

    logger.info("Atualizando tabelas físicas...")

    for table_name, file_name in TABLES.items():

        parquet_path = PROCESSED_PATH / file_name

        table = f"main.{quote_identifier(table_name)}"
        parquet = quote_literal(parquet_path.as_posix())

        logger.info(f"Atualizando tabela: {table_name}")

        conn.execute(f"DELETE FROM {table}")

        conn.execute(f"""
            INSERT INTO {table}
            SELECT *
            FROM read_parquet({parquet})
        """)

        table_count = conn.execute(
            f"SELECT COUNT(*) FROM {table}"
        ).fetchone()[0]

        parquet_count = conn.execute(f"""
            SELECT COUNT(*)
            FROM read_parquet({parquet})
        """).fetchone()[0]

        if table_count != parquet_count:
            raise RuntimeError(
                f"Contagem divergente em '{table_name}': "
                f"tabela={table_count}, parquet={parquet_count}"
            )

        logger.info(
            f"Tabela '{table_name}' atualizada: "
            f"{table_count:,} registros."
        )


# =====================================
# BUILD VIEWS
# =====================================

def build_views(conn):
    """
    Executa os SQLs das treze Views na ordem
    de dependência definida em VIEW_BUILD_ORDER.
    """

    logger.info("Atualizando views analíticas...")

    for view_name in VIEW_BUILD_ORDER:

        sql_file = SQL_VIEWS_PATH / f"{view_name}.sql"

        logger.info(f"Executando: {sql_file.name}")

        sql = sql_file.read_text(encoding="utf-8")

        conn.execute(sql)

        logger.info(f"View atualizada: {view_name}")


# =====================================
# VALIDATE FINAL STRUCTURES
# =====================================

def validate_structures(conn):
    """
    Confirma tipos e acessibilidade das tabelas e views.
    """

    logger.info("Validando estruturas finais...")

    validate_database_objects(conn)

    for table_name in TABLES:

        count = conn.execute(
            f"SELECT COUNT(*) FROM main.{quote_identifier(table_name)}"
        ).fetchone()[0]

        logger.info(
            f"Tabela validada: {table_name} ({count:,} registros)"
        )

    for view_name in VIEW_BUILD_ORDER:

        count = conn.execute(
            f"SELECT COUNT(*) FROM main.{quote_identifier(view_name)}"
        ).fetchone()[0]

        logger.info(
            f"View validada: {view_name} ({count:,} registros)"
        )

    logger.info("Todas as 19 estruturas foram validadas.")


# =====================================
# MAIN
# =====================================

def main():

    logger.info("=" * 50)
    logger.info("BUILD ANALYTICS LAYER STARTED")
    logger.info("=" * 50)

    validate_files()

    logger.info(f"Conectando ao DuckDB: {DATABASE_PATH}")

    conn = duckdb.connect(str(DATABASE_PATH))

    try:

        # Verificação antes de qualquer alteração.
        validate_database_objects(conn)

        logger.info("Iniciando transação...")

        conn.execute("BEGIN TRANSACTION")

        try:

            build_tables(conn)

            build_views(conn)

            validate_structures(conn)

            conn.execute("COMMIT")

            logger.info("Transação confirmada.")

        except Exception:

            logger.exception(
                "Falha durante a atualização. "
                "Tentando reverter a transação..."
            )

            try:
                conn.execute("ROLLBACK")
                logger.info("Rollback executado.")
            except Exception:
                logger.exception(
                    "Não foi possível confirmar o rollback."
                )

            raise

    finally:

        conn.close()

        logger.info("Conexão DuckDB encerrada.")

    logger.info("=" * 50)
    logger.info("BUILD ANALYTICS LAYER FINISHED SUCCESSFULLY")
    logger.info("=" * 50)


# =====================================
# ENTRY POINT
# =====================================

if __name__ == "__main__":
    main()

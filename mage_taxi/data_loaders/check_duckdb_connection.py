import os
from os import path

from mage_ai.io.config import ConfigFileLoader
from mage_ai.io.duckdb import DuckDB
from mage_ai.settings.repo import get_repo_path

if 'data_loader' not in globals():
    from mage_ai.data_preparation.decorators import data_loader
if 'test' not in globals():
    from mage_ai.data_preparation.decorators import test


@data_loader
def check_duckdb_connection(*args, **kwargs):
    """
    Environment smoke test (no ETL logic): Mage -> DuckDB via io_config.yaml.

    Always open DuckDB with a `with` block so the file lock is released
    before the next block (dbt) opens the same file.
    """
    config_path = path.join(get_repo_path(), 'io_config.yaml')
    with DuckDB.with_config(ConfigFileLoader(config_path, 'default')) as loader:
        return loader.load("""
            SELECT schema_name,
                   version()          AS duckdb_version,
                   current_database() AS database
            FROM information_schema.schemata
            WHERE catalog_name = current_database()
            ORDER BY schema_name
        """)


@test
def test_output(output, *args) -> None:
    missing = {'staging', 'quarantine', 'dds', 'etl'} - set(output['schema_name'])
    assert not missing, f'Missing schemas {missing}: run scripts/check_env.py once'
    expected = 'v' + os.environ.get('DUCKDB_VERSION', '1.5.6')
    assert output['duckdb_version'][0] == expected, output['duckdb_version'][0]

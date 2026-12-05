"""Shared ETL helpers for the Mage pipelines (Người 1: tasks 1.2–1.4).

    settings  – config.toml + DuckDB connection (same settings as dbt)
    metadata  – etl.source_config / etl.watermark / etl.etl_run_log
    staging   – load Yellow Taxi parquet + zone lookup CSV, check shapefile
"""

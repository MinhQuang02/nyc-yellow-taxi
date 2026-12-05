# =====================================================================
# One image for the whole team: Mage (orchestration) + dbt-duckdb +
# DuckDB (Python + CLI) + geo libs. Used by every service in
# docker-compose.yml so Mage, dbt CLI and ad-hoc scripts all run the
# SAME library versions against the SAME DuckDB file.
# =====================================================================
ARG MAGE_VERSION=0.9.81
ARG PYTHON_VERSION=3.11
FROM mageai/mageai:${MAGE_VERSION}-python${PYTHON_VERSION}

ARG DUCKDB_VERSION=1.5.6

# 1) Python packages (see requirements.txt for the reasoning per pin).
#    The Mage base image already has a few unrelated `pip check` conflicts
#    (singer-python, dbt-mysql, clickhouse-sqlalchemy...). We fail the build
#    only if OUR install introduces a NEW conflict.
COPY docker/mage/requirements.txt /tmp/nyc_taxi_requirements.txt
RUN set -eux; \
    (pip check || true) | sort > /tmp/pipcheck_before.txt; \
    pip install --no-cache-dir -r /tmp/nyc_taxi_requirements.txt; \
    (pip check || true) | sort > /tmp/pipcheck_after.txt; \
    new_conflicts="$(comm -13 /tmp/pipcheck_before.txt /tmp/pipcheck_after.txt)"; \
    if [ -n "$new_conflicts" ]; then echo "NEW dependency conflicts:"; echo "$new_conflicts"; exit 1; fi; \
    python -c "import duckdb; v = duckdb.__version__; assert v == '${DUCKDB_VERSION}', f'duckdb {v} != ${DUCKDB_VERSION}'; print('duckdb', v)"

# 2) DuckDB CLI, same version as the Python package (for `duckdb` shell).
RUN set -eux; \
    arch="$(dpkg --print-architecture)"; \
    curl -fsSL "https://github.com/duckdb/duckdb/releases/download/v${DUCKDB_VERSION}/duckdb_cli-linux-${arch}.gz" \
      | gunzip > /usr/local/bin/duckdb; \
    chmod +x /usr/local/bin/duckdb; \
    duckdb --version

# 3) Pre-install DuckDB extensions into the image so pipelines never need
#    internet at run time (spatial: shapefile/ST_Transform for dim_zone).
RUN python -c "import duckdb; c = duckdb.connect(); [c.install_extension(e) for e in ('spatial', 'httpfs')]; print('extensions ok')"

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

WORKDIR /home/src

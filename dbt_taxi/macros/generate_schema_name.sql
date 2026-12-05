{#
  Use the configured +schema name as-is (staging, quarantine, dds, etl)
  instead of dbt's default "<target_schema>_<custom_schema>" (e.g. main_dds),
  so table names match the design doc and Power BI sees dds.fact_trip.
#}
{% macro generate_schema_name(custom_schema_name, node) -%}
    {%- if custom_schema_name is none -%}
        {{ target.schema }}
    {%- else -%}
        {{ custom_schema_name | trim }}
    {%- endif -%}
{%- endmacro %}

# NYC Yellow Taxi – Data Warehouse (CSC12107, Nhóm 1 – 23HTTT2)

Môi trường phát triển dùng chung cho đồ án: **Source → Staging → DDS** trên một file DuckDB, điều phối bằng Mage, biến đổi và kiểm thử bằng dbt, báo cáo bằng Power BI (ODBC).

```
data/raw (parquet, csv, shp) ──► Mage ──► DuckDB: staging ─► quarantine ─► dds ─► Power BI (ODBC, read-only)
                                   │            ▲      dbt build + dbt test   │
                                   └──── etl (metadata: run_log, watermark) ──┘
```

Tất cả công cụ, trừ Power BI, chạy trong **một Docker image duy nhất**. Vì vậy máy của mọi thành viên dùng cùng phiên bản thư viện và cùng file `warehouse/nyc_taxi.duckdb`.

## 1. Phiên bản đã chốt

| Thành phần | Phiên bản | Lý do |
|---|---|---|
| Mage | `mageai/mageai:0.9.81-python3.11` | Bản mới nhất có tag Python 3.11, đúng yêu cầu của GV |
| Python | 3.11.18 (trong image) | Theo khuyến nghị của GV |
| DuckDB (Python + CLI) | **1.5.6** | Dòng 1.5.x theo yêu cầu của GV. Python, CLI và ODBC dùng cùng một bản |
| dbt-core / dbt-duckdb | 1.10.20 / 1.10.1 | Đúng bản Mage 0.9.81 tích hợp. Nâng dbt dễ làm hỏng dbt block của Mage |
| pandas / pyarrow / numpy | 2.3.3 / 25.0.1 / 1.26.4 | Giữ nguyên theo Mage (Mage yêu cầu pandas<3, pyarrow<26) |
| geopandas / pyproj / pyogrio | 1.1.4 / 3.7.2 / 0.12.1 | Đọc shapefile và đổi tọa độ sang WGS84. geopandas 1.2 cần numpy≥2 nên không dùng |
| DuckDB extensions | `spatial`, `httpfs` (cài sẵn trong image) | `ST_Read`/`ST_Transform` cho `dim_zone`. Chạy không cần Internet |
| DuckDB ODBC (Windows) | **v1.5.6.0**, 64-bit | Khớp DuckDB 1.5.6 để Power BI đọc được file |
| Power BI Desktop | Bản 64-bit hiện hành (Microsoft Store) | Bắt buộc 64-bit để dùng driver ODBC amd64 |

Toàn bộ phiên bản được ghim ở [docker/mage/requirements.txt](docker/mage/requirements.txt) và [docker/mage/Dockerfile](docker/mage/Dockerfile). Khi build, image so `pip check` với image gốc của Mage. Nếu phát sinh xung đột phụ thuộc mới thì build sẽ dừng.

## 2. Cài đặt lần đầu

Yêu cầu: Git, Docker Desktop (WSL2). Nên cấp ≥ 8 GB RAM cho WSL trong `%UserProfile%\.wslconfig`.

```bash
git clone <repo-url> nyc-yellow-taxi && cd nyc-yellow-taxi
cp .env.example .env                 # tùy chọn: đổi cổng, RAM DuckDB
docker compose build                 # ~5–10 phút lần đầu (image ~5.8 GB)

# Kiểm tra môi trường, đồng thời tạo 4 schema staging/quarantine/dds/etl
docker compose run --rm shell -c "python scripts/check_env.py"

# Tải 24 file Yellow Taxi 2024–2025 (~1.6 GB) vào data/raw/yellow_tripdata/
docker compose run --rm shell -c "python scripts/download_tlc_data.py"

docker compose up -d                 # Mage UI: http://localhost:6789
```

Kết quả mong đợi của `check_env.py`: `11/11 checks passed`. Script kiểm tra phiên bản, file nguồn (265 zone, 263 polygon), quyền đọc/ghi DuckDB, extension spatial, geopandas, Mage `io_config` → DuckDB, `dbt debug` và `dbt parse`.

Trong Mage có sẵn pipeline **`env_smoke_test`** (Mage → DuckDB → `dbt debug`) để thử nhanh trên UI. Pipeline này không chứa logic ETL và có thể xóa khi đã có pipeline thật.

## 3. Cấu trúc thư mục

```
.
├── config.toml                # Cấu hình nguồn (năm, đường dẫn, URL) – nguồn cho etl.source_config
├── docker-compose.yml         # mage, dbt, shell, dbt-docs
├── docker/mage/               # Dockerfile + requirements (pin phiên bản)
├── data/raw/                  # SOURCE – không sửa tay
│   ├── yellow_tripdata/       #   parquet theo tháng (không commit, tải bằng script)
│   ├── taxi_zone_lookup.csv   #   265 zone
│   └── taxi_zones/            #   shapefile 263 polygon (EPSG:2263)
├── mage_taxi/                 # Project Mage: pipelines, data_loaders, transformers, custom…
│   └── io_config.yaml         #   profile DuckDB (đọc DUCKDB_PATH)
├── dbt_taxi/                  # Project dbt (cũng được mount vào mage_taxi/dbt/dbt_taxi)
│   ├── models/staging/        #   stg_yellow_trips_clean, reject_yellow_trips (+schema: quarantine)
│   ├── models/dds/            #   dim_*, fact_trip
│   ├── tests/                 #   singular tests T01, T02, T03, T09, T10, T12
│   ├── seeds/                 #   danh mục tĩnh → schema etl
│   ├── macros/                #   generate_schema_name: schema giữ đúng tên staging/dds/…
│   └── profiles.yml           #   kết nối DuckDB (commit chung, không có bí mật)
├── warehouse/nyc_taxi.duckdb  # DW dùng chung (không commit)
├── powerbi/                   # .pbix + hướng dẫn ODBC
└── scripts/                   # check_env.py, download_tlc_data.py, windows/setup_duckdb_odbc.ps1
```

| Người | Làm việc chủ yếu ở |
|---|---|
| 1 – Nạp nguồn, metadata, điều phối | `mage_taxi/` (pipelines, data_loaders), `config.toml`, `dbt_taxi/tests/t12_*` |
| 2 – Clean, Quarantine, quy tắc | `dbt_taxi/models/staging/`, `dbt_taxi/seeds/`, `tests/t01_*`, `t10_*` |
| 3 – Dimension, fact | `dbt_taxi/models/dds/`, `tests/t02_*`, `t03_*`, `t09_*` |
| 4 – Power BI | `powerbi/`, [powerbi/README.md](powerbi/README.md) |

## 4. Lệnh thường dùng

| Việc | Lệnh |
|---|---|
| Bật / tắt Mage | `docker compose up -d` / `docker compose down` |
| Xem log Mage | `docker compose logs -f mage` |
| Chạy lệnh dbt bất kỳ | `docker compose run --rm dbt <lệnh>`, ví dụ `dbt build --select staging` |
| Shell (python, dbt, duckdb CLI) | `docker compose run --rm shell` |
| Truy vấn nhanh DW | `docker compose run --rm shell -c "duckdb -readonly warehouse/nyc_taxi.duckdb"` |
| dbt docs (lineage) | `docker compose --profile docs up dbt-docs` → http://localhost:8080 |
| Chạy pipeline Mage từ CLI | `docker compose exec mage mage run mage_taxi <pipeline>` |
| Build lại sau khi đổi phiên bản | `docker compose build && docker compose up -d` |

Bên trong container, repo nằm ở `/home/src` và DuckDB nằm ở `/home/src/warehouse/nyc_taxi.duckdb`. Biến môi trường `DUCKDB_PATH` đã được đặt sẵn.

## 5. Quy tắc làm việc với DuckDB (quan trọng)

DuckDB chỉ cho phép **một tiến trình ghi** vào file tại một thời điểm. Đã kiểm thử trên Docker Desktop/Windows: khóa có hiệu lực giữa các container và giữa container với Windows. File không bị hỏng, nhưng tiến trình đến sau sẽ báo lỗi:

- `Could not set lock on file ... Conflicting lock is held` nghĩa là có tiến trình khác đang ghi, ví dụ một pipeline Mage, `dbt run` hoặc `duckdb` CLI đang mở.
- `Permission denied` khi Mage/dbt ghi nghĩa là **Power BI đang mở file**. Cần đóng Power BI Desktop hoặc chờ Refresh xong.

Cách làm:
1. Trong code Python của Mage, luôn mở DuckDB bằng `with DuckDB.with_config(...) as loader:` hoặc `with duckdb.connect(...) as con:` để nhả khóa ngay sau khi dùng.
2. Không chạy `dbt run` từ CLI trong lúc một pipeline Mage đang ghi.
3. Chỉ Refresh Power BI **sau khi** ETL và dbt test đã xong. Power BI chỉ mở file ở chế độ `read_only`.

## 6. Power BI

Xem [powerbi/README.md](powerbi/README.md). Tóm tắt:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\setup_duckdb_odbc.ps1
```

Script cài DuckDB ODBC v1.5.6.0 (cần đồng ý UAC), tạo User DSN `NYC_Taxi_DW` trỏ tới `warehouse\nyc_taxi.duckdb` ở chế độ `read_only`, rồi thử kết nối.

## 7. Đổi phiên bản

Phải đổi **đồng bộ** ở cả 4 nơi: `.env` (`DUCKDB_VERSION`), `docker/mage/requirements.txt`, `scripts/windows/setup_duckdb_odbc.ps1` (`$OdbcVersion`) và bảng ở mục 1. Sau đó chạy `docker compose build` và `check_env.py`.

## 8. Sự cố thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| Cổng 6789/8080 đã bị dùng | Đổi `MAGE_PORT` / `DBT_DOCS_PORT` trong `.env` |
| DuckDB báo hết bộ nhớ | Giảm `DUCKDB_MEMORY_LIMIT` trong `.env`, hoặc tăng `memory` trong `.wslconfig` |
| Lỗi `\r` / `bad interpreter` khi chạy script | File bị CRLF: `git config core.autocrlf false`, rồi checkout lại (`.gitattributes` ép LF) |
| Mage không thấy project dbt | Kiểm tra mount `./dbt_taxi:/home/src/mage_taxi/dbt/dbt_taxi` và chạy `check_env.py` |
| Thêm thư viện Python | Thêm vào `docker/mage/requirements.txt` rồi `docker compose build`. **Không** thêm vào `mage_taxi/requirements.txt`, vì Mage cài lại file này mỗi lần khởi động và có thể phá các phiên bản đã ghim |

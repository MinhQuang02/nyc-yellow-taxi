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

**macOS (Apple Silicon, đã chạy thử trên M3):** dùng Docker Desktop for Mac. Image Mage có bản arm64 nên build và chạy như trên Windows. Vào *Settings → Resources* đặt Memory ≥ 8 GB, vì bước dbt làm sạch 90 triệu dòng dùng gần hết 6 GB của `DUCKDB_MEMORY_LIMIT`. Các lệnh bên dưới giữ nguyên.

```bash
git clone <repo-url> nyc-yellow-taxi && cd nyc-yellow-taxi
cp .env.example .env                 # tùy chọn: đổi cổng, RAM DuckDB
docker compose build                 # ~5–10 phút lần đầu (image ~5.8 GB)

# Kiểm tra môi trường, đồng thời tạo 4 schema staging/quarantine/dds/etl
docker compose run --rm shell -c "python scripts/check_env.py"

# Tải 24 file Yellow Taxi 2024–2025 (~1.6 GB) vào data/raw/yellow_tripdata/
docker compose run --rm shell -c "python scripts/download_tlc_data.py"

docker compose up -d                 # Mage UI: http://localhost:6789

# Chạy ETL: Source -> Staging -> dbt -> dbt test -> watermark (lần đầu ~1–2 phút)
docker compose exec mage mage run mage_taxi nyc_taxi_etl --test
```

Kết quả mong đợi của `check_env.py`: `11/11 checks passed`. Script kiểm tra phiên bản, file nguồn (265 zone, 263 polygon), quyền đọc/ghi DuckDB, extension spatial, geopandas, Mage `io_config` → DuckDB, `dbt debug` và `dbt parse`.

**Đăng nhập Mage:** `admin@admin.com` / `admin`. Đây là tài khoản mặc định của Mage 0.9.81, mỗi máy có một tài khoản riêng lưu trong volume `mage_data`. Cổng 6789 và 8080 chỉ mở trên `127.0.0.1`, nên máy khác trong mạng LAN không vào được.

Trong Mage có sẵn pipeline **`env_smoke_test`** (Mage → DuckDB → `dbt debug`) để thử nhanh trên UI. Pipeline này không chứa logic ETL.

## 2b. Pipeline ETL `nyc_taxi_etl` (Người 1 – task 1.2 → 1.5)

Các block chạy nối tiếp, vì DuckDB chỉ cho một tiến trình ghi. Mỗi bước ghi một dòng vào `etl.etl_run_log`:

| Block | `step_name` | Việc |
|---|---|---|
| `etl_start_run` | — | Tạo schema và bảng `etl.*`. Đồng bộ `config.toml` sang `etl.source_config`. Đọc `etl.watermark` rồi lập danh sách tháng cần nạp. Sinh `run_id` |
| `load_stg_taxi_zone_lookup` | `load_zone_lookup` | Nạp lại toàn bộ CSV vào `staging.stg_taxi_zone_lookup`, **chỉ khi nội dung thay đổi**. Nếu không đổi thì ghi `skipped` |
| `check_taxi_zones_shapefile` | `check_zone_shapefile` | Kiểm tra đủ file .shp/.shx/.dbf/.prj, CRS NAD83 Long Island, 263 polygon, và mọi LocationID có trong lookup. Shapefile vẫn để ở `data/raw/` để dbt đọc bằng `ST_Read` |
| `load_stg_yellow_trips` | `load_staging` (mỗi tháng một dòng) | Mỗi tháng là **một giao dịch** gồm `DELETE source_month` và `INSERT` từ parquet vào `staging.stg_yellow_trips`, có thêm `source_file`, `source_month`, `load_run_id`, `load_timestamp`, `batch_id`. Sau đó đối soát số dòng file với số dòng đã nạp; lệch thì ROLLBACK. Tháng đã có trong staging từ cùng file sẽ được `skipped` |
| `dbt_clean` | `dbt_clean` | `dbt seed` rồi `dbt run --exclude dds`: clean, quarantine, seed `etl.*` (Người 2) |
| `dbt_dds` | `dbt_dds` | `dbt run --select dds`: 8 dimension và `fact_trip` (Người 3) |
| `dbt_test` | `dbt_test` | **Lượt test 1:** `dbt test --exclude t12_etl_log_complete`. Danh sách test lỗi được ghi vào `error_message` |
| `dbt_test_t12` | `dbt_test_t12` | **Lượt test 2:** `dbt test --select t12_etl_log_complete`, truyền `run_id` và danh sách tháng dự kiến. Chạy sau khi dòng `dbt_test` đã được ghi, để T12 kiểm tra được cả dòng đó |
| `update_watermark` | `update_watermark` | Khi cả hai lượt đạt: đặt `etl.watermark.last_loaded_month` bằng tháng cuối của chuỗi tháng liên tục có trong staging, ghi log, **đóng kết nối ghi**, rồi mở file `read_only` từ một process khác để chứng minh khóa đã được nhả (Power BI Refresh được) |
| `etl_run_summary` | — | In toàn bộ log của lần chạy, kèm đối soát số dòng theo tháng. **Pipeline báo lỗi ở block này** nếu có bước `failed` |

**Khi có bước lỗi:** các bước phía sau vẫn chạy nhưng chỉ ghi `skipped` với lý do `upstream step failed: <bước>; watermark kept at <giá trị cũ>`. Watermark giữ nguyên, và `etl_run_summary` làm pipeline báo lỗi.

dbt được gọi bằng subprocess. Block Python phải đóng kết nối DuckDB trước khi gọi, xem [mage_taxi/utils/etl/orchestration.py](mage_taxi/utils/etl/orchestration.py).

Staging **giữ nguyên giá trị nguồn**. Chỉ có hai thay đổi: đổi tên `Airport_fee` thành `airport_fee`, và thêm cột `cbd_congestion_fee` = NULL cho các file 2024 (R01). Việc làm sạch thuộc về dbt (Người 2). Model dbt đọc dữ liệu bằng `{{ source('staging', 'stg_yellow_trips') }}`, được khai báo trong [dbt_taxi/models/staging/_sources.yml](dbt_taxi/models/staging/_sources.yml).

**Chọn tháng cần nạp:** lấy các tháng trong khoảng năm của `config.toml` mà lớn hơn `etl.watermark.last_loaded_month`. Có thể ép nạp lại bằng biến runtime:

```bash
docker compose exec mage mage run mage_taxi nyc_taxi_etl --test --runtime-vars '{"reload_months": "2024-02,2025-07"}'
docker compose exec mage mage run mage_taxi nyc_taxi_etl --test --runtime-vars '{"full_reload": true}'
```

Trên UI: mở pipeline → **Run @once** → nhập biến `reload_months` / `full_reload`. Cờ `--test` chạy thêm các block test của Mage (265 zone, 263 polygon, khóa ghi đã nhả); không có cờ này, `mage run` vẫn báo lỗi khi có bước `failed`.

### Kiểm thử của Người 1 (task 1.5)

- **Test theo cột** trong [_sources.yml](dbt_taxi/models/staging/_sources.yml), chạy ở lượt 1:
  - `not_null` cho các cột metadata bắt buộc của `etl.source_config`, `etl.watermark`, `etl.etl_run_log`, và cho các cột lô nạp của hai bảng staging;
  - `unique` cho khóa của `source_config` và `watermark`;
  - `accepted_values` cho `etl_run_log.status` (`success`/`failed`/`skipped`) và `source_config.source_type`.
- **T12** [t12_etl_log_complete.sql](dbt_taxi/tests/t12_etl_log_complete.sql) trả về một dòng cho mỗi vấn đề sau:
  - tháng dự kiến thiếu dòng `load_staging` hoặc có trạng thái khác `success`/`skipped`;
  - bước chung thiếu dòng hoặc sai trạng thái. Bước `load_zone_lookup` và `check_zone_shapefile` chấp nhận `success`/`skipped`; bước `dbt_clean`, `dbt_dds` và `dbt_test` phải là `success`;
  - có bước `failed`;
  - một bước bị ghi trùng.

  Nếu chạy tay mà không truyền biến, T12 kiểm tra lần chạy gần nhất.

> **Người 2, 3 khi phát triển:** dùng `dbt build --exclude t12_etl_log_complete`. T12 kiểm tra nhật ký của lần chạy Mage gần nhất, nên sẽ báo lỗi nếu lần chạy đó lỗi, không liên quan đến model đang viết.

**Thử tình huống test lỗi** (demo "test lỗi → watermark giữ nguyên"):

```bash
printf 'select 1 as simulated_failure\n' > dbt_taxi/tests/tmp_simulated_failure.sql
docker compose exec mage mage run mage_taxi nyc_taxi_etl --test   # dbt_test failed, watermark giữ nguyên
rm dbt_taxi/tests/tmp_simulated_failure.sql
docker compose exec mage mage run mage_taxi nyc_taxi_etl --test   # đạt, watermark được cập nhật
```

**Truy vết một lần chạy** (`etl.etl_run_log`, mỗi dòng ứng với một `run_id` × `step_name` × `source_month`):

```sql
-- Các bước bị lỗi
SELECT run_id, step_name, source_month, status, rows_read, rows_loaded, error_message
FROM etl.etl_run_log WHERE status = 'failed' ORDER BY started_at DESC;

-- Kết quả test và watermark theo từng lần chạy
SELECT run_id, step_name, status, rows_loaded AS ok, rows_rejected AS failed, error_message
FROM etl.etl_run_log
WHERE step_name IN ('dbt_test', 'dbt_test_t12', 'update_watermark') ORDER BY started_at;
SELECT * FROM etl.watermark;

-- Đối soát số dòng theo file
SELECT source_month, source_file, count(*) AS rows_in_staging
FROM staging.stg_yellow_trips GROUP BY ALL ORDER BY 1;
```

`status` có ba giá trị: `success`, `failed`, `skipped`. Với các bước dbt, `rows_loaded` là số node/test đạt và `rows_rejected` là số node/test lỗi.

Kết quả đã kiểm chứng:
- 24 tháng với **89.892.322 dòng**, khớp báo cáo profiling. Zone lookup có 265 dòng, shapefile có 263 polygon.
- Ép nạp lại một tháng cho ra đúng số dòng cũ.
- Có test lỗi: watermark giữ nguyên (NULL, sau đó 2025-12-01).
- Test đạt: watermark chuyển NULL → 2025-12-01, và file mở được `read_only` từ process khác.

## 2c. Làm sạch & Quarantine (Người 2 – task 2.1 → 2.5)

Bước `dbt_clean` của pipeline chạy `dbt seed` rồi `dbt run --exclude dds`. Lệnh này dựng các bảng sau từ **toàn bộ** `staging.stg_yellow_trips`, để cặp đảo/huỷ và bản ghi trùng được xét cả giữa các tháng:

| Thành phần | Vai trò |
|---|---|
| [`int_yellow_trips_routed`](dbt_taxi/models/staging/int_yellow_trips_routed.sql) (ephemeral) | Tạo `trip_id` (hash 64-bit của 20 cột nguồn, không gồm metadata). Gán mỗi dòng đúng một nhánh: **R02** → **R15** → `clean` |
| [`staging.stg_yellow_trips_clean`](dbt_taxi/models/staging/stg_yellow_trips_clean.sql) | Bảng 34: tên snake_case, kiểu cố định, ngày/giờ đón trả, `duration_min`, `speed_mph`, `extra_net`, 7 cờ chất lượng. Đầu vào của `dds.fact_trip` (Người 3) |
| [`quarantine.reject_yellow_trips`](dbt_taxi/models/staging/reject_yellow_trips.sql) | Bảng 35: dòng bị loại, giữ nguyên mọi cột staging và metadata lô nạp, thêm `reject_rule`, `reject_reason`, `rejected_at` |
| [`etl.data_quality_rule`](dbt_taxi/seeds/data_quality_rule.csv) (seed) | Bảng 39: 6 quy tắc R02, R03, R04, R05, R06, R17. Model đọc `status` khi chạy: `A` thì áp dụng; `I` thì tắt (R02 không loại dòng, R04–R06 không gắn cờ) |

**Công thức từng quy tắc** (Bảng 32):

| Mã | Cách xử lý trong dbt |
|---|---|
| R01 | Đổi tên sang snake_case. Ép kiểu: các mã → SMALLINT, quãng đường → DECIMAL(9,2), tiền → DECIMAL(10,2). `cbd_congestion_fee` = 0 với chuyến đón trước 2025 |
| R02 | `year(tpep_pickup_datetime)` ngoài `var('start_year')`–`var('end_year')` (hoặc NULL) → quarantine |
| R15 | Trùng cả 20 cột nguồn với một dòng khác → giữ bản đầu theo `source_month, load_timestamp, source_file, batch_id`; bản thừa → quarantine. Chỉ so sánh đủ 20 cột trên những `trip_id` xuất hiện nhiều lần |
| R03 | Giữ chuyến có ngày đón khác tháng của file. `pickup_date`/`pickup_hour` lấy từ thời điểm thực tế, `source_month` giữ để đối soát |
| R04 | `is_valid_duration` = 0 < (dropoff − pickup) ≤ 6 giờ. Nếu sai thì `duration_min` và `speed_mph` = NULL |
| R05 | `is_zero_distance` = `trip_distance = 0`. `speed_mph` chỉ tính khi quãng đường > 0 |
| R06, R11 | `is_outlier` = > 100 dặm, > 80 mph hoặc total > 1000 USD; hoặc `passenger_count` > 6 |
| R07 | Dòng total âm ghép **một–một** với dòng dương có cùng pickup, dropoff, `pu_location_id` và `|total|`. Dòng âm thứ k của một khoá ghép với dòng dương thứ k (thứ tự theo `trip_id`). Cả hai dòng của cặp có `is_reversal` |
| R08 | `is_refund` = total < 0 và không được R07 ghép |
| R09 | Flex Fare (`payment_type` 0) được giữ. `rate_code_id` 99/NULL → -1, `store_and_fwd_flag` NULL → `U`, phí congestion/airport NULL giữ NULL. Có cờ `is_flex_fare` |
| R12 | `extra_net` = extra − congestion − airport − cbd (khoản thiếu tính là 0) với VendorID 1; = extra với hãng khác |
| R13 | `is_amount_mismatch` = `payment_type` ≠ 0 và \|total − (fare + extra_net + mta + tip + tolls + improvement + congestion + airport + cbd)\| > 0,01 USD |
| R17 | Giữ chuyến total = 0, chỉ thống kê theo `payment_type` |

**Kiểm thử** (chạy trong lượt test 1):
- Theo cột ([_staging__models.yml](dbt_taxi/models/staging/_staging__models.yml), [_seeds.yml](dbt_taxi/seeds/_seeds.yml)):
  - `trip_id` unique + not_null;
  - not_null cho 7 cờ, `source_month`, `load_run_id` của cả hai bảng;
  - `reject_rule` not_null + accepted_values `R02`/`R15`;
  - not_null cho `reject_reason`, `rejected_at` và metadata lô nạp `source_file`, `load_timestamp`, `batch_id` của bảng reject, để mỗi dòng bị loại truy được lý do và lô nạp;
  - `rule_code` unique + not_null.
- [T01](dbt_taxi/tests/t01_raw_equals_clean_plus_reject.sql): theo từng `source_month`, raw = clean + reject, và mã loại hợp lệ.
- [T10](dbt_taxi/tests/t10_total_equals_components.sql): với dòng không Flex Fare và không cờ R13, total khớp tổng thành phần (có `extra_net`) trong 0,01 USD.

**Kết quả đối soát (24 tháng, 06/12/2026)**: [analyses/nguoi2_doi_soat.sql](dbt_taxi/analyses/nguoi2_doi_soat.sql). Chạy lại bằng:

```bash
docker compose run --rm shell -c "cd dbt_taxi && dbt compile --select nguoi2_doi_soat -q && cd .. && duckdb -readonly warehouse/nyc_taxi.duckdb < dbt_taxi/target/compiled/dbt_taxi/analyses/nguoi2_doi_soat.sql"
```

| Chỉ tiêu | Kết quả | Đối chiếu profiling |
|---|---|---|
| Staging / clean | 89.892.322 / 89.892.258 | 89.892.322 dòng nguồn |
| Quarantine R02 / R15 | **59 / 5** | 59 / 5 ✓ |
| R03 – giữ chuyến khác tháng file | 575 | 634 lệch tháng − 59 R02 ✓ |
| R04 – thời lượng không hợp lệ | 596.733 | 559.814 (T3) + 36.939 (T4) − 20 dòng đã vào quarantine ✓ |
| R05 – quãng đường 0 | 2.179.260 | 2.179.263 (D1) − 3 dòng đã vào quarantine ✓ |
| R06/R11 – ngoại lệ | 28.615 | |
| R07 – cặp đảo/huỷ | 1.400.592 cặp (2.801.184 dòng) | 1.400.593 dòng âm có cặp trên dữ liệu thô; cặp còn lại (đón 31/12/2002) đã vào quarantine theo R02 ✓. Chỉ 1 khoá có nhiều ứng viên (2 dòng âm, 2 dòng dương), vẫn ghép đủ 2 cặp |
| R08 – hoàn tiền | 182.472 | = 1.583.064 dòng âm − 1.400.592 |
| R09 – Flex Fare | 15.703.126 | 15.703.126 ✓ |
| R13 – lệch thành phần tiền | 384.738 (VendorID 7: 247.662, tức 46% chuyến của hãng) | 384.892. 154 chuyến VendorID 7 lệch đúng 0,01 USD: profiling dùng số thực nên tính chúng là lệch, còn DECIMAL coi 0,01 là trong sai số |
| R13 – ghi nhận riêng: tiền mặt có tip / phí CBD trước 05/01/2025 | 3.359 / 406 | 3.359 / 406 ✓. 5 trong 406 chuyến đón trước 2025 nên CBD được đưa về 0 (R01); 401 chuyến từ 01–04/01/2025 giữ nguyên |
| R17 – total = 0 theo payment_type 0/1/2/3/4/5 | 1.231 / 1.185 / 1.705 / 2.966 / 4.771 / 5 (tổng 11.863) | 11.863 ✓ |
| Kiểm tra lại `duration_min`, `speed_mph`, `extra_net`, CBD trước 2025 | 0 sai lệch | |

Thời gian trên MacBook M3 (Docker 8 GB): `dbt seed` + `dbt run --exclude dds` + `dbt test` khoảng 10 phút.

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
│   ├── pipelines/nyc_taxi_etl #   pipeline Source -> Staging -> dbt -> test -> watermark
│   ├── utils/etl/             #   code dùng chung: settings, metadata (etl.*), staging, orchestration (dbt/watermark)
│   └── io_config.yaml         #   profile DuckDB (đọc DUCKDB_PATH)
├── dbt_taxi/                  # Project dbt (cũng được mount vào mage_taxi/dbt/dbt_taxi)
│   ├── models/staging/        #   _sources.yml (staging + etl), stg_yellow_trips_clean, reject_yellow_trips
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
| 1 – Nạp nguồn, metadata, điều phối | `mage_taxi/` (pipelines, data_loaders, custom, utils/etl), `config.toml`, `_sources.yml`, `dbt_taxi/tests/t12_*` |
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
| Chạy pipeline Mage từ CLI | `docker compose exec mage mage run mage_taxi <pipeline> --test` |
| Build lại sau khi đổi phiên bản | `docker compose build && docker compose up -d` |

Bên trong container, repo nằm ở `/home/src` và DuckDB nằm ở `/home/src/warehouse/nyc_taxi.duckdb`. Biến môi trường `DUCKDB_PATH` đã được đặt sẵn.

## 5. Quy tắc làm việc với DuckDB (quan trọng)

DuckDB chỉ cho phép **một tiến trình ghi** vào file tại một thời điểm. Đã kiểm thử trên Docker Desktop/Windows: khóa có hiệu lực giữa các container và giữa container với Windows. File không bị hỏng, nhưng tiến trình đến sau sẽ báo lỗi:

- `Could not set lock on file ... Conflicting lock is held` nghĩa là có tiến trình khác đang ghi, ví dụ một pipeline Mage, `dbt run` hoặc `duckdb` CLI đang mở.
- `Permission denied` khi Mage/dbt ghi nghĩa là **Power BI đang mở file**. Cần đóng Power BI Desktop hoặc chờ Refresh xong.

Cách làm:
1. Trong code Python của Mage, luôn mở DuckDB bằng `with connect() as con:` (từ `mage_taxi.utils.etl.settings`, cùng thiết lập bộ nhớ với dbt) hoặc `with DuckDB.with_config(...) as loader:` để nhả khóa ngay sau khi dùng. Các block ghi DuckDB trong cùng một pipeline phải nối tiếp nhau, không chạy song song.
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

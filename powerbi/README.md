# Nhập dữ liệu DDS vào Power BI từ Parquet

Power BI Desktop dùng chế độ **Import** để đọc 9 tệp trong `warehouse/parquet/`. Mỗi tệp tương ứng với một bảng DDS. Nếu đã có đủ tệp của lần nạp cần phân tích, chuyển đến bước 2.

## 1. Xuất dữ liệu sau khi chạy Mage

Sau khi pipeline `nyc_taxi_etl` chạy thành công, mở terminal tại thư mục gốc dự án. Chạy hai lệnh sau để tạo thư mục đầu ra và mở DuckDB CLI trong Docker.

```sh
docker compose run --rm shell -c "mkdir -p warehouse/parquet"
docker compose run --rm shell -c "duckdb -readonly warehouse/nyc_taxi.duckdb"
```

Trong DuckDB CLI, chạy toàn bộ các lệnh sau. Các tệp cùng tên sẽ được ghi đè.

```sql
COPY dds.dim_date TO 'warehouse/parquet/dim_date.parquet' (FORMAT PARQUET);
COPY dds.dim_time TO 'warehouse/parquet/dim_time.parquet' (FORMAT PARQUET);
COPY dds.dim_zone TO 'warehouse/parquet/dim_zone.parquet' (FORMAT PARQUET);
COPY dds.dim_vendor TO 'warehouse/parquet/dim_vendor.parquet' (FORMAT PARQUET);
COPY dds.dim_payment_type TO 'warehouse/parquet/dim_payment_type.parquet' (FORMAT PARQUET);
COPY dds.dim_rate_code TO 'warehouse/parquet/dim_rate_code.parquet' (FORMAT PARQUET);
COPY dds.dim_passenger_group TO 'warehouse/parquet/dim_passenger_group.parquet' (FORMAT PARQUET);
COPY dds.dim_distance_band TO 'warehouse/parquet/dim_distance_band.parquet' (FORMAT PARQUET);
COPY dds.fact_trip TO 'warehouse/parquet/fact_trip.parquet' (FORMAT PARQUET);
```

Kiểm tra cả 9 lệnh đều thành công rồi nhập `.quit` để đóng DuckDB CLI. Thư mục `warehouse/parquet/` trên máy sẽ chứa 8 tệp dimension và 1 tệp fact.

## 2. Nhập vào Power BI Desktop

1. Chọn **Home → Get data → More → Parquet → Connect**.
2. Chọn **Basic** và nhập đường dẫn tuyệt đối đến một tệp trên máy, ví dụ `D:\nyc-yellow-taxi\warehouse\parquet\dim_date.parquet`.
3. Chọn **Transform Data**, đặt tên truy vấn theo tên bảng (ví dụ `dim_date`), rồi chọn **Close & Apply**.
4. Lặp lại cho các bảng còn lại. Trong **Model view**, kiểm tra quan hệ giữa `fact_trip` và các bảng chiều.

Nếu dùng báo cáo `.pbix` đã có sẵn, mở **Transform Data** và kiểm tra bước **Source** của từng truy vấn. Khi chuyển sang máy khác, cập nhật đường dẫn đến thư mục Parquet trên máy đó rồi chọn **Close & Apply**.

## 3. Làm mới báo cáo

Sau mỗi lần nạp dữ liệu mới, chạy lại bước 1 rồi chọn **Home → Refresh** trong Power BI Desktop. Power BI đọc lại các tệp theo đường dẫn đã lưu. Nếu một lệnh xuất bị lỗi, hãy xuất lại đủ bộ trước khi làm mới để các bảng cùng phản ánh một lần nạp.

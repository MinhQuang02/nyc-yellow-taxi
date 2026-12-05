# Power BI ↔ DuckDB (ODBC, Import)

Power BI Desktop chạy trên Windows và đọc trực tiếp file `warehouse\nyc_taxi.duckdb` do Mage/dbt tạo trong Docker. Chế độ kết nối là ODBC, Import, `read_only`.

## Yêu cầu

- Power BI Desktop **64-bit** (bản Microsoft Store tự cập nhật).
- DuckDB ODBC driver **v1.5.6.0 amd64**, cùng phiên bản DuckDB 1.5.6 với Docker image.

## Cài đặt (một lần mỗi máy)

Chạy từ thư mục gốc repo:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\windows\setup_duckdb_odbc.ps1
```

Script thực hiện:
1. Tải `duckdb_odbc-windows-amd64.zip` v1.5.6.0 vào `%LOCALAPPDATA%\duckdb_odbc\v1.5.6.0`. Không xóa thư mục này, vì driver được nạp từ đây.
2. Chạy `odbc_install.exe`. Bước này cần đồng ý UAC (quyền admin) và đăng ký driver tên `DuckDB Driver`.
3. Tạo User DSN 64-bit **`NYC_Taxi_DW`** với `Database=<repo>\warehouse\nyc_taxi.duckdb` và `access_mode=read_only`.
4. Thử kết nối. Kết quả mong đợi: `OK DuckDB v1.5.6 via ODBC | access_mode: read_only | schemas: dds, etl, main, quarantine, staging`. Script báo lỗi nếu DSN không ở chế độ `read_only`.

Driver DuckDB chỉ lưu khóa `database` khi tạo DSN, nên script ghi `access_mode=read_only` trực tiếp vào registry `HKCU\Software\ODBC\ODBC.INI\NYC_Taxi_DW`. Nếu tạo DSN bằng tay qua `odbcad32.exe`, hãy thêm giá trị chuỗi này bằng tay.

Máy nào đã chạy script phiên bản cũ (trước commit sửa lỗi này) thì DSN đang ở chế độ đọc/ghi. Chạy lại `setup_duckdb_odbc.ps1 -SkipInstall` để sửa.

Nếu repo nằm ở đường dẫn khác trên máy bạn, chạy lại script hoặc thêm `-Database <đường dẫn>`. Nếu chỉ muốn tạo lại DSN mà không cài driver, thêm `-SkipInstall`.

## Kết nối trong Power BI

1. **Get Data → ODBC → Data source name (DSN): `NYC_Taxi_DW`**, rồi chọn Import.
2. Chọn các bảng trong schema `dds` (`fact_trip`, `dim_*`). Không dùng `staging`/`quarantine` cho báo cáo.
3. Lưu file `.pbix` vào thư mục `powerbi/`.

## Quy trình Refresh

1. Chờ pipeline Mage chạy xong. Thứ tự là nạp → dbt build → dbt test → cập nhật watermark.
2. Bấm **Refresh** trong Power BI.

Trong lúc Power BI đang mở hoặc đang Refresh, ETL ghi vào file sẽ báo `Permission denied`. Ngược lại, khi ETL đang ghi thì Refresh sẽ báo lỗi khóa file. Đây là cơ chế bảo vệ của DuckDB, file không bị hỏng. Chỉ cần làm lần lượt từng bên.

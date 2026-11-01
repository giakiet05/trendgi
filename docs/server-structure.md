# Cấu trúc Go server

Cấu trúc được chốt ngày 01/11/2026 tại `apps/server`.

## 1. Tổ chức

Server dùng Go và Gin theo modular monolith. Một process phục vụ API và các tác vụ điều phối; `cmd/bootstrap` là lệnh quản trị riêng trong cùng Go module. Mỗi module nghiệp vụ tự wiring bằng `module.go`; `app.go` quản lý tài nguyên dùng chung và vòng đời ứng dụng.

Module `scraper` hiện có config và seed channel. Keyword, run, scheduler và tracker được bổ sung khi triển khai. Các module Processor, Topic và Trend được tạo theo phạm vi được duyệt sau này.

## 2. Cây thư mục hiện tại

Lược file test và chi tiết các package hạ tầng:

```text
apps/server/
├── cmd/
│   ├── server/main.go
│   └── bootstrap/main.go
├── internal/
│   ├── app/app.go
│   ├── config/
│   ├── httpserver/
│   ├── infrastructure/
│   │   └── mongodb/
│   └── scraper/
│       ├── module.go
│       ├── model/
│       │   ├── source.go
│       │   ├── config.go
│       │   ├── seed_channel.go
│       │   ├── keyword.go
│       │   └── errors.go
│       ├── service/
│       │   ├── config_service.go
│       │   ├── seed_channel_service.go
│       │   └── keyword_service.go
│       ├── mongo/
│       │   ├── config_repository.go
│       │   ├── seed_channel_repository.go
│       │   ├── keyword_repository.go
│       │   ├── indexes.go
│       │   └── errors.go
│       ├── http/
│       │   ├── dto/
│       │   │   ├── config_dto.go
│       │   │   ├── seed_channel_dto.go
│       │   │   ├── keyword_dto.go
│       │   │   └── errors.go
│       │   ├── handler/
│       │   │   ├── config_handler.go
│       │   │   ├── seed_channel_handler.go
│       │   │   ├── keyword_handler.go
│       │   │   └── errors.go
│       │   └── router/
│       │       ├── config_routes.go
│       │       ├── seed_channel_routes.go
│       │       └── keyword_routes.go
│       └── remote/
├── go.mod
├── go.sum
├── Dockerfile
├── .env.example
└── README.md
```

`remote/` hiện chưa có implementation. Test nằm cạnh code; HTTP tests dùng package `handler_test` để đi qua router thật mà không tạo vòng import.

## 3. Trách nhiệm

| Thành phần | Trách nhiệm |
| :--- | :--- |
| `cmd/server` | Load config, structured logging, nhận signal và chạy app. |
| `cmd/bootstrap` | Tạo index của phần đã triển khai, chạy lặp lại an toàn; không tự sinh seed data. |
| `app` | Tạo MongoDB client và HTTP server, khởi tạo các module, quản lý startup/shutdown; tạo `/api/v1` và mount scraper tại `/scrapers`. |
| `config` | Load và validate environment của server. |
| `httpserver` | Router chung, middleware, JSON decoder, response envelope và probes. |
| `infrastructure/mongodb` | Connection pool, database handle, readiness và disconnect dùng chung. |
| `scraper/module.go` | Tạo repository → service → handler; nhận scraper group, tạo `/:source` và gom đăng ký các nhóm config/seed/keyword. Không sở hữu MongoDB client. |
| `scraper/model` | Struct, enum, lỗi nghiệp vụ và quy tắc list dùng chung; giữ BSON tag trong MVP. |
| `scraper/service` | Validation, normalization và logic nghiệp vụ; repository interface nằm trong file service tương ứng, trước struct service. |
| `scraper/mongo` | Implement repository, query, atomic update, indexes và chuyển lỗi MongoDB. |
| `scraper/http/dto` | Request/response JSON, required field, source-specific payload, query parsing và lỗi input. |
| `scraper/http/handler` | Nhận request, gọi service qua interface do handler định nghĩa, map response/error. |
| `scraper/http/router` | Mỗi file đăng ký một resource bằng relative path: `/config`, `/seed-channels` hoặc `/keywords`. |

## 4. Hướng phụ thuộc và wiring

```text
app → scraper/module.go → mongo + service + HTTP handlers/router

http/router → http/handler → http/dto → model
http/handler → model và interface service do handler định nghĩa
service → model và repository interface do service định nghĩa
mongo → model + repository interface trong service
```

- Các package con không import package gốc `scraper`; `model` không import các layer còn lại.
- Service nhận `context.Context` và Go values; không nhận Gin context, MongoDB collection hoặc BSON query.
- Dùng manual constructor DI. Thêm tính năng scraper thì bổ sung wiring tại `scraper/module.go`; `app.go` chỉ thay đổi khi cần lắp thêm module hoặc tài nguyên dùng chung.
- Service gọi trực tiếp `github.com/google/uuid` để tạo và parse UUID; tại nơi nhận ID, kiểm tra version 7, variant và format lowercase. Timestamp nghiệp vụ được quản lý riêng.
- `app` sở hữu MongoDB client và đóng pool sau HTTP shutdown. Module nhận database handle và logger; việc khởi tạo module không thực hiện query hoặc bootstrap.
- `app` tạo `/api/v1` và truyền `api.Group("/scrapers")` vào `Module.RegisterRoutes`. Module tạo source group `/:source` và gọi các hàm trong từng file resource; không có file router trung gian để gom thêm một lần. URL public nằm dưới `/api/v1/scrapers/:source` cho config, seed và keyword.
- Unique index `(source, target_key)` của seed và `(source, query)` của keyword được tạo bằng `cmd/bootstrap` trước khi nhận dữ liệu mới. PUT giới hạn theo ID và source; `is_active=false` tắt target và giữ record.
- Query keyword được gom khoảng trắng, chuyển lowercase và giới hạn 1–200 ký tự. POST luôn tạo origin `USER`; PUT giữ nguyên origin. News không hỗ trợ keyword.
- HTTP DTO tách khỏi model BSON. Chỉ tạo persistence document riêng khi shape lưu trữ khác model nghiệp vụ đủ để cần mapping.

Thứ tự đọc: `model/` → `module.go` → file resource trong `http/router/` → `http/handler/` → `http/dto/` → `service/` → `mongo/`. Đọc `app/app.go` để xem module được mount dưới API version.

## 5. Ranh giới data

Server đọc/ghi cấu hình, target và run metadata trong MongoDB, gửi đầy đủ seed/keyword và optional overrides qua private HTTP. Scraper không truy cập MongoDB; item cào được chỉ publish vào Kafka. Processor validate và preprocess rồi lưu mọi item đạt chất lượng trước các bước phân tích tiếp theo. Server không cần Kafka client cho phạm vi điều phối scraper hiện tại.

## 6. Tài liệu liên quan

- [API contract](04-api.md)
- [MongoDB schema](05-database.md)
- [System architecture](03-architecture.md)
- [Go và Gin](adr/0005-golang-gin-api-backend.md)

# Cấu trúc Go server

Ngày chốt: 28/10/2026. Thư mục hiện tại: `apps/server`.

## 1. Phạm vi và tổ chức

Server dùng Go và Gin, tổ chức theo modular monolith: một ứng dụng, một binary và một Go module. Các module nghiệp vụ nằm trong `internal/`; bên trong mỗi module, logic đi theo route → handler → service → repository hoặc external client.

MVP chỉ dựng module `scraper` để quản lý config, seed channel, keyword, lịch chạy và run metadata. Scheduler và tracker chạy trong cùng process server. Các module quản lý Processor, Topic và Trend được bổ sung khi triển khai phần tương ứng.

Adapter HTTP, MongoDB và private scraper client nằm trong module sở hữu chúng. Riêng MongoDB client dùng chung nằm tại `internal/infrastructure/mongodb`; package này chỉ quản lý connection pool, readiness và disconnect, không chứa repository nghiệp vụ.

## 2. Cây thư mục và file dự kiến

```text
apps/server/
├── cmd/
│   └── server/
│       └── main.go
├── internal/
│   ├── app/
│   │   └── app.go
│   ├── config/
│   │   └── config.go
│   ├── httpserver/
│   │   ├── server.go
│   │   ├── middleware.go
│   │   ├── error_codes.go
│   │   ├── errors.go
│   │   ├── json.go
│   │   ├── response.go
│   │   └── health.go
│   ├── infrastructure/
│   │   └── mongodb/
│   │       └── client.go
│   └── scraper/
│       ├── model.go
│       ├── errors.go
│       ├── config_repository.go
│       ├── client.go
│       ├── config_service.go
│       ├── target_service.go
│       ├── run_service.go
│       ├── scheduler.go
│       ├── tracker.go
│       ├── http/
│       │   ├── routes.go
│       │   ├── config_dto.go
│       │   ├── scraper_handler.go
│       │   ├── config_handler.go
│       │   ├── seed_channel_handler.go
│       │   ├── keyword_handler.go
│       │   └── run_handler.go
│       ├── mongo/
│       │   ├── indexes.go
│       │   ├── config_repository.go
│       │   ├── seed_channel_repository.go
│       │   ├── keyword_repository.go
│       │   └── run_repository.go
│       └── remote/
│           ├── client.go
│           └── payload.go
├── go.mod
├── go.sum
├── Dockerfile
├── .env.example
└── README.md
```

Cây trên là đích tổ chức code. Bước dựng khung chỉ tạo thư mục và `.gitkeep` để Git lưu được thư mục rỗng. Các file Go, Go module và README được tạo khi bắt đầu code; `Dockerfile` và `.env.example` đã tồn tại.

## 3. Trách nhiệm

| Thành phần | Trách nhiệm |
| :--- | :--- |
| `cmd/server` | Entry point: đọc config, cấu hình structured logging, chạy app và nhận tín hiệu shutdown. |
| `app` | Khởi tạo MongoDB connection, HTTP client và services; inject dependency; quản lý startup/shutdown của HTTP server, scheduler và tracker. |
| `config` | Đọc và validate environment của server. |
| `httpserver` | HTTP server và router chung, middleware, response envelope và deployment probes. |
| `infrastructure/mongodb` | Tạo connection pool MongoDB dùng chung, cung cấp database handle, readiness và graceful disconnect. |
| `scraper/model.go` | Model nghiệp vụ của config, seed channel, keyword, run và các enum. |
| `scraper/*_repository.go` | Các repository interface nhỏ theo nhu cầu của service. |
| `scraper/client.go` | Interface gửi private poll command, lấy snapshot và kiểm tra readiness. |
| `scraper/*_service.go` | Business rules, validation nghiệp vụ và phối hợp repository/client. |
| `scraper/scheduler.go` | Tính lịch đến hạn và gọi run service. |
| `scraper/tracker.go` | Theo dõi poll đã dispatch, cập nhật trạng thái và aggregate result qua repository. |
| `scraper/http` | Đăng ký routes, đọc/validate HTTP input, gọi service và map response/error. |
| `scraper/mongo` | Implement repository bằng MongoDB, query, atomic update và indexes. |
| `scraper/remote` | Implement private scraper HTTP client, timeout, payload và response mapping. |

## 4. Dependency và model

```text
scraper/http   ──→ scraper service ──→ repository/client interfaces
scraper/mongo ──→ scraper interfaces và models
scraper/remote ─→ scraper interfaces và models
app ──→ infrastructure/mongodb và các scraper adapter

app khởi tạo shared MongoDB client và nối repository → service → handler.
```

- `*gin.Context` chỉ dùng ở HTTP adapter; service nhận `context.Context` và Go values.
- Package `scraper` không import các adapter con `http`, `mongo`, `remote`.
- Service phụ thuộc interface, không nhận `mongo.Collection`, `bson.M` hoặc HTTP response của thư viện.
- Dùng DI thủ công qua constructor; `app.New()` khởi tạo repository → service → handler khi có adapter thực tế. Chưa dùng DI container như `samber/do`.
- Cho phép model nghiệp vụ dùng chung với persistence và có `bson` tag trong MVP. Tag không tự tạo dependency tới MongoDB driver.
- Chỉ tách BSON document và thêm `mongo/document.go` khi persistence shape khác business model đủ để cần mapping riêng.
- HTTP DTO và private poll payload nằm trong adapter tương ứng.
- Module khác gọi chức năng scraper qua API Go rõ ràng, không trực tiếp query collection của scraper.
- Test đặt cạnh code tương ứng; integration và runtime verification chạy trong Docker.

## 5. Ranh giới data

- Server đọc/ghi cấu hình, target và run metadata trong MongoDB.
- Server gửi đầy đủ định nghĩa seed, keyword và optional overrides xuống scraper qua private HTTP.
- Scraper không truy cập MongoDB; item cào được chỉ publish vào Kafka.
- Processor validate và preprocess, rồi lưu mọi item đạt chất lượng vào MongoDB trước các bước phân tích tiếp theo.
- Server không cần Kafka client cho scope điều phối scraper hiện tại.

## 6. Tên ứng dụng

Giữ `apps/server` trong lần dựng khung này. Server vừa phục vụ HTTP API, vừa chạy scheduler và tracker. `apps/api` cũng phù hợp nếu muốn gọi theo giao diện mà Dashboard sử dụng; `apps/hub` nhấn mạnh điều phối nhưng cần giải thích thêm vai trò.

Trong kiến trúc tổng thể, backend bao gồm server, scraper và Processor. Tên riêng của một service nên mô tả trách nhiệm của service đó; dùng `backend` cho server vẫn là cách gọi thông dụng nhưng ít cụ thể hơn trong monorepo này.

## 7. Tài liệu liên quan

- [API contract](04-api.md)
- [MongoDB schema](05-database.md)
- [System architecture](03-architecture.md)
- [Go và Gin](adr/0005-golang-gin-api-backend.md)

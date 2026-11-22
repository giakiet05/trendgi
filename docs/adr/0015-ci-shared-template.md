# ADR-0015: CI/CD qua template dùng chung, Compose làm manifest

> Status: Accepted<br>
> Date: 2026-11-17<br>
> Liên quan: [giakiet05/ci-templates](https://github.com/giakiet05/ci-templates), [`deploy/compose.yaml`](../../deploy/compose.yaml), [`.github/workflows/pipeline.yml`](../../.github/workflows/pipeline.yml)

## Bối cảnh

- Repo chưa có CI. Lint, test và build image đều chạy tay, nên lỗi chỉ lộ ra lúc chạy stack. Ví dụ: `apps/scraper/uv.lock` đã lệch với `pyproject.toml` từ 2026-11-04 mà không ai biết.
- Đây là monorepo 3 ngôn ngữ (Go, Python, TypeScript) với 7 service build image. Các repo khác của tác giả có repo một service, có repo nhiều service, nhưng đều deploy dạng container.
- `deploy/docker-compose.yml` cũ trộn chung app, hạ tầng (Kafka, MongoDB, MinIO), công cụ (kafbat-ui, mongo-express) và lab DB. Đích deploy (Coolify trên home server) dùng hạ tầng chung, không chạy Kafka/MongoDB riêng cho từng repo.

## Các phương án

- **A. Workflow viết riêng trong repo này:**
  - Nhanh cho một repo.
  - Repo sau phải chép lại, các bản chép lệch nhau dần, sửa lỗi phải sửa N nơi.
- **B. Template dùng chung, mỗi repo một file gọi (chọn):**
  - Một reusable workflow ở `giakiet05/ci-templates`, gắn version (`@main` khi phát triển, `@v1` khi ổn định).
  - Repo tự mô tả mình qua quy ước, không qua cấu hình pipeline: `compose.yaml` liệt kê các image (service có `build:` + `image:`), Makefile cạnh mỗi Dockerfile có `lint`/`test` (tuỳ chọn `test-integration`, `ci-setup`).
  - Phải tách Compose: `compose.yaml` chỉ chứa app, `compose.dev.yaml` chứa hạ tầng và công cụ cho máy local.
- **C. Bắt mỗi repo một Dockerfile ở root (như template GitLab ở công ty):**
  - Không cần cấu hình gì thêm.
  - Không chứa được monorepo.

## Quyết định

> In the context of adding CI/CD to a three-language monorepo while future repos should reuse the same pipeline, facing services that differ in language, shape and infrastructure needs, we decided to call one shared reusable workflow that treats the deploy Compose file as the image manifest and each app's Makefile as the lint/test contract, building every image once per commit and promoting that same image on a `v*` tag, to keep one pipeline for every container repo, accepting a Compose split into app and dev files and a Makefile per app, because pipeline configuration per repo drifts and a single Dockerfile per repo cannot express a monorepo.

## Hệ quả

- **Image:** `ghcr.io/giakiet05/thesis-<service>`. PR (vào `dev` hoặc `main`) chỉ lint, test và build thử service thay đổi, không push. Merge PR vào `main` build **mọi** image, quét Trivy, push `:sha-<7 ký tự>` và dời `:main`. Tag `vX.Y.Z` trên commit của `main` chỉ gắn lại tag (promote), không build. Push lên `dev` không chạy gì. (Cập nhật 2026-11-19 theo ADR 0001 của ci-templates: bỏ build trên `dev`, bỏ carry và luật fast-forward.)
- **Lint ưu tiên lỗi thật và bảo mật:**
  - Go: `golangci-lint` bộ `standard` + `gosec`, cấu hình ở `apps/server/.golangci.yml`.
  - Python: `ruff` với E4/E7/E9/F/B/S/I, cấu hình chung ở `/ruff.toml`.
  - Dashboard: ESLint + `tsc`.
  - Các chỗ `noqa` đều ghi lý do.
- **Chạy local:** `cd deploy && docker compose --profile ... up` (`COMPOSE_FILE` trong `deploy/.env` gộp `compose.yaml`, `compose.override.yaml`, `compose.dev.yaml`; xem `deploy/README.md`). Project name vẫn là `deploy`, nên volume cũ vẫn dùng được.
- **Deploy:** `pipeline.yml` để `deploy: coolify` từ 22/11/2026: tag `v*` deploy lên Coolify trên home server (cần secret `COOLIFY_*`). Hạ tầng chung (Kafka, MongoDB, MinIO) là resource riêng, nối với app qua network `infra` (xem `deploy/README.md`). Các khối `build:` và `x-ci` đã tách ra `deploy/compose.override.yaml` (khai báo `build-compose-file`, 21/11/2026), vì Coolify tự build lại image khi thấy `build:` (ADR 0002 của ci-templates); `compose.yaml` cũng không còn profile, để Coolify chạy đủ mọi service.
- **Integration test của scraper** (Kafka/S3) vẫn tự skip trong CI, vì chưa có target `test-integration` cho scraper. Server và processor đã có.

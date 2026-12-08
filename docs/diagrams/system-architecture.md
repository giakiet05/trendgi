# Current container view

Reviewed with [the architecture](../03-architecture.md) on 2026-12-08. This diagram describes implemented components, not an availability or capacity measurement.

```mermaid
flowchart LR
    Admin[React admin web] -->|REST| API[Go Backend]
    API -->|SSE notices| Admin
    Public[Astro public web] -->|Publication reads / feedback / traffic| API
    API -->|Private HTTP jobs and polls| Processor[Python Processor]
    API -->|Private HTTP| Scrapers[Five Python scrapers]
    API --> Backup[Backup worker]
    Scrapers --> Kafka[(Kafka)]
    Kafka --> Processor
    Scrapers --> Media[(S3 / MinIO)]
    Processor --> Media
    API --> DB[(MongoDB)]
    Processor --> DB
    API --> Cache[(Optional Redis)]
    Backup --> DB
    Backup --> Media
    Backup --> Drive[Google Drive]
```

# Sơ đồ Kiến trúc Tổng thể Hệ thống (System Architecture)

Sơ đồ thể hiện luồng dữ liệu toàn trình từ tầng thu thập đa nguồn, qua hàng đợi thông điệp Kafka, tầng xử lý dữ liệu và AI (PySpark, HDBSCAN, LLM), đến cơ sở dữ liệu MongoDB, Backend API và giao diện Web Dashboard.

```mermaid
flowchart LR
    %% ==========================================
    %% TẦNG NGUỒN DỮ LIỆU (DATA SOURCES)
    %% ==========================================
    subgraph SOURCES ["fa:fa-globe Nguồn Dữ Liệu Mục Tiêu"]
        direction TB
        SRC_YT["fa:fa-youtube YouTube API"]
        SRC_TT["fa:fa-video TikTok Crawlers"]
        SRC_NEWS["fa:fa-newspaper Báo Điện Tử RSS"]
        SRC_TH["fa:fa-comments Threads Data"]
    end

    %% ==========================================
    %% TẦNG THU THẬP (INGESTION LAYER - GO)
    %% ==========================================
    subgraph INGESTION ["fa:fa-bolt Tầng Thu Thập (Go Workers)"]
        direction TB
        W_YT["YouTube Worker"]
        W_TT["TikTok Worker"]
        W_NEWS["News Worker"]
        W_TH["Threads Worker"]
    end

    %% ==========================================
    %% HÀNG ĐỢI THÔNG ĐIỆP (MESSAGE BROKER)
    %% ==========================================
    subgraph BROKER ["fa:fa-layer-group Hàng Đợi Thông Điệp"]
        KAFKA[("fa:fa-cubes Apache Kafka<br/>KRaft Cluster")]
    end

    %% ==========================================
    %% TẦNG XỬ LÝ & AI (PROCESSING & AI PIPELINE - PYTHON)
    %% ==========================================
    subgraph PROCESSING ["fa:fa-microchip Tầng Xử Lý & AI (Python Pipeline)"]
        direction TB
        SPARK["fa:fa-cogs Tiền Xử Lý & Lọc Rác<br/>(Apache PySpark)"]
        EMBED["fa:fa-project-diagram Text Embedding<br/>(Vietnamese SBERT)"]
        CLUSTER["fa:fa-chart-network Gom Cụm Tự Thích Ứng<br/>(HDBSCAN)"]
        DEDUP["fa:fa-filter Khử Trùng Lặp & Tính Điểm<br/>(Scoring & Lifecycle)"]
        LLM["fa:fa-brain Phân Tích Cấp Cụm<br/>(Large Language Model)"]

        SPARK --> EMBED --> CLUSTER --> DEDUP --> LLM
    end

    %% ==========================================
    %% TẦNG LƯU TRỮ & SERVING
    %% ==========================================
    subgraph SERVING ["fa:fa-database Lưu Trữ & Backend (Go)"]
        direction TB
        MONGO[("fa:fa-database MongoDB 7.0<br/>Clusters & Trends")]
        API["fa:fa-server Go Backend API<br/>(RESTful Service)"]
        MONGO <--> API
    end

    %% ==========================================
    %% TẦNG GIAO DIỆN (PRESENTATION LAYER)
    %% ==========================================
    subgraph PRESENTATION ["fa:fa-desktop Giao Diện Người Dùng"]
        DASHBOARD["fa:fa-chart-line Web Dashboard<br/>(Next.js & TypeScript)"]
    end

    %% ==========================================
    %% LUỒNG KẾT NỐI CHÍNH
    %% ==========================================
    SRC_YT --> W_YT
    SRC_TT --> W_TT
    SRC_NEWS --> W_NEWS
    SRC_TH --> W_TH

    W_YT --> KAFKA
    W_TT --> KAFKA
    W_NEWS --> KAFKA
    W_TH --> KAFKA

    KAFKA -->|Batch 15-30 phút| SPARK
    LLM -->|Ghi nhận kết quả| MONGO
    API -->|Cung cấp dữ liệu| DASHBOARD

    %% ==========================================
    %% STYLING (BẢNG MÀU PHÂN TẦNG HIỆN ĐẠI)
    %% ==========================================
    classDef sourceStyle fill:#f8fafc,stroke:#94a3b8,stroke-width:1px,color:#1e293b
    classDef workerStyle fill:#eff6ff,stroke:#60a5fa,stroke-width:1px,color:#1e3a8a
    classDef brokerStyle fill:#fef3c7,stroke:#f59e0b,stroke-width:1px,color:#78350f
    classDef aiStyle fill:#f3e8ff,stroke:#c084fc,stroke-width:1px,color:#581c87
    classDef storeStyle fill:#ecfdf5,stroke:#34d399,stroke-width:1px,color:#064e3b
    classDef uiStyle fill:#fff1f2,stroke:#fb7185,stroke-width:1px,color:#881337

    class SRC_YT,SRC_TT,SRC_NEWS,SRC_TH sourceStyle
    class W_YT,W_TT,W_NEWS,W_TH workerStyle
    class KAFKA brokerStyle
    class SPARK,EMBED,CLUSTER,DEDUP,LLM aiStyle
    class MONGO,API storeStyle
    class DASHBOARD uiStyle
```

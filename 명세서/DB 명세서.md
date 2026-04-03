# 데이터베이스 명세서

## 1. 개요

| 항목 | 내용 |
| :--- | :--- |
| **DBMS** | PostgreSQL |
| **Extensions** | `vector`, `uuid-ossp` |

### 주요 특징

- S3 클라우드 스토리지 연동 아키텍처
- JSONB 속성을 활용한 카테고리(서랍장) 필터링
- 대량 데이터 초기 적재(Bulk Insert) 최적화: 벡터 인덱스(HNSW)는 데이터 적재 **후** 생성 예정

---

## 2. 테이블 목록

| 테이블명 | 논리명 | 설명 |
| :--- | :--- | :--- |
| `documents` | 원본 문서 마스터 | S3에 업로드된 파일의 원본 정보 및 스토리지 접근 경로 관리 |
| `document_chunks` | 텍스트 청크 및 벡터 | 문서를 분할한 텍스트 조각, 임베딩 벡터, 카테고리 메타데이터 관리 |

---

## 3. 테이블 상세 명세

### 3.1. `documents` (원본 문서 마스터)

S3 버킷에 업로드된 매뉴얼, 시방서, 도면 등 원본 파일의 정보를 저장합니다.

#### Columns

| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 (Comment) |
| :--- | :--- | :---: | :---: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 문서 고유 식별자 |
| `file_name` | `VARCHAR(255)` | - | N | - | 원본 파일명 (확장자 포함) |
| `s3_url` | `TEXT` | - | N | - | S3 저장소 내 파일 경로 (예: `s3://bucket/path/file.pdf`) |
| `file_type` | `VARCHAR(50)` | - | Y | - | 파일 확장자 (`pdf`, `txt` 등) |
| `created_at` | `TIMESTAMPTZ` | - | Y | `CURRENT_TIMESTAMP` | 문서 DB 등록 일시 |

#### Indexes

| 인덱스명 | 유형 | 비고 |
| :--- | :--- | :--- |
| `documents_pkey` | Primary Key | `id` |

---

### 3.2. `document_chunks` (텍스트 청크 및 벡터)

원본 문서를 일정 단위로 나눈 텍스트(Chunk)와 임베딩 벡터, 검색 범위를 좁히기 위한 메타데이터(서랍장 라벨)를 저장합니다.

#### Columns

| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 (Comment) |
| :--- | :--- | :---: | :---: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 청크 고유 식별자 |
| `document_id` | `UUID` | FK | Y | - | 원본 문서 ID (`documents.id` 참조, `ON DELETE CASCADE`) |
| `chunk_index` | `INTEGER` | - | Y | - | 원본 문서 내 텍스트 조각의 순서 |
| `content` | `TEXT` | - | N | - | 추출된 실제 텍스트 내용 |
| `metadata` | `JSONB` | - | Y | - | 청크 단위 메타데이터 (서랍장 분류용 JSON) |
| `embedding` | `VECTOR(1024)` | - | Y | - | 텍스트 임베딩 벡터 (임시 1024차원) |

#### Indexes

| 인덱스명 | 유형 | 대상 | 목적 |
| :--- | :--- | :--- | :--- |
| `document_chunks_pkey` | Primary Key | `id` | - |
| `idx_document_chunks_metadata` | GIN | `metadata` | JSONB 내부 필드(예: `{"doc_type": "시방서"}`) 기반 고속 필터링 |

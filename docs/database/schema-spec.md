# 데이터베이스 설계 명세서 (Database Specification)

## 1. 개요

| 항목           | 내용                  |
| :------------- | :-------------------- |
| **DBMS**       | PostgreSQL            |
| **Extensions** | `vector`, `uuid-ossp` |

### 주요 특징

- S3 클라우드 스토리지 연동 아키텍처
- JSONB 속성을 활용한 카테고리(서랍장) 및 출처 필터링
- 대량 데이터 초기 적재(Bulk Insert) 최적화: 벡터 인덱스(HNSW)는 데이터 적재 **후** 생성 예정
- **보안 및 수명 주기 관리: 임시 시방서의 S3 및 DB 데이터 자동 파기(Auto-Expiration) 지원**

---

## 2. 테이블 목록

| 테이블명          | 논리명              | 설명                                                                      |
| :---------------- | :------------------ | :------------------------------------------------------------------------ |
| `documents`       | 정규 문서 마스터    | 회사 차원의 공식 승인 문서 관리 (영구 보관)                               |
| `temp_documents`  | 임시 문서 마스터    | 사용자가 특정 기간만 참조하기 위해 업로드한 문서 관리 (기간 만료 시 파기) |
| `document_chunks` | 텍스트 청크 및 벡터 | 문서를 분할한 텍스트 조각 및 임베딩 벡터 통합 보관소                      |

---

## 3. 테이블 상세 명세

### 3.1. `documents` (정규 문서 마스터)

S3 버킷에 업로드된 공식 매뉴얼, 시방서 등 원본 파일의 정보를 저장합니다.

#### Columns

| 컬럼명       | 데이터 타입    | PK/FK | Null | Default              | 설명 (Comment)                |
| :----------- | :------------- | :---: | :--: | :------------------- | :---------------------------- |
| `id`         | `UUID`         |  PK   |  N   | `uuid_generate_v4()` | 문서 고유 식별자              |
| `file_name`  | `VARCHAR(255)` |   -   |  N   | -                    | 원본 파일명 (확장자 포함)     |
| `s3_url`     | `TEXT`         |   -   |  N   | -                    | S3 저장소 내 파일 경로        |
| `file_type`  | `VARCHAR(50)`  |   -   |  Y   | -                    | 파일 확장자 (`pdf`, `txt` 등) |
| `created_at` | `TIMESTAMPTZ`  |   -   |  Y   | `CURRENT_TIMESTAMP`  | 문서 DB 등록 일시             |

#### Indexes

| 인덱스명         | 유형        | 비고 |
| :--------------- | :---------- | :--- |
| `documents_pkey` | Primary Key | `id` |

---

### 3.2. `temp_documents` (임시 문서 마스터)

오토캐드 플러그인 등을 통해 사용자가 개별적으로 업로드한 임시 문서를 관리합니다. 설정된 `expires_at`이 지나면 백그라운드 스케줄러에 의해 삭제됩니다.

#### Columns

| 컬럼명         | 데이터 타입    | PK/FK | Null | Default              | 설명 (Comment)                                    |
| :------------- | :------------- | :---: | :--: | :------------------- | :------------------------------------------------ |
| `id`           | `UUID`         |  PK   |  N   | `uuid_generate_v4()` | 임시 문서 고유 식별자                             |
| `user_id`      | `UUID`         |   -   |  N   | -                    | 등록자(유료 회원) 고유 식별자                     |
| `project_id`   | `VARCHAR(50)`  |   -   |  N   | -                    | 프로젝트 식별 코드                                |
| `session_id`   | `VARCHAR(50)`  |   -   |  N   | -                    | 사용자 세션 식별자                                |
| `file_name`    | `VARCHAR(255)` |   -   |  N   | -                    | 원본 파일명                                       |
| `storage_type` | `VARCHAR(20)`  |   -   |  N   | -                    | 저장소 환경 (s3 등)                               |
| `storage_url`  | `TEXT`         |   -   |  N   | -                    | 스토리지 내 물리적 경로                           |
| `comment`      | `TEXT`         |   -   |  Y   | -                    | 사용자 추가 메모                                  |
| `status`       | `VARCHAR(20)`  |   -   |  Y   | `'pending'`          | 데이터 처리 상태 (pending, processing, completed) |
| `expires_at`   | `TIMESTAMPTZ`  |   -   |  N   | -                    | 자동 파기 예정 일시 (UTC 기준 저장)               |
| `created_at`   | `TIMESTAMPTZ`  |   -   |  Y   | `CURRENT_TIMESTAMP`  | 데이터 생성 일시                                  |

#### Indexes

| 인덱스명              | 유형        | 비고 |
| :-------------------- | :---------- | :--- |
| `temp_documents_pkey` | Primary Key | `id` |

---

### 3.3. `document_chunks` (텍스트 청크 및 벡터)

원본 문서를 일정 단위로 나눈 텍스트 조각과 벡터를 저장합니다. `documents`와 `temp_documents` 양쪽의 데이터를 모두 수용하기 위해 물리적인 외래키(FK) 제약조건을 해제했습니다.

#### Columns

| 컬럼명        | 데이터 타입    |   PK/FK   | Null | Default              | 설명 (Comment)                                               |
| :------------ | :------------- | :-------: | :--: | :------------------- | :----------------------------------------------------------- |
| `id`          | `UUID`         |    PK     |  N   | `uuid_generate_v4()` | 청크 고유 식별자                                             |
| `document_id` | `UUID`         | 논리적 FK |  N   | -                    | 원본 문서 ID (`documents.id` 또는 `temp_documents.id` 매핑)  |
| `chunk_index` | `INTEGER`      |     -     |  Y   | -                    | 원본 문서 내 텍스트 조각의 순서                              |
| `content`     | `TEXT`         |     -     |  N   | -                    | 추출된 실제 텍스트 내용                                      |
| `metadata`    | `JSONB`        |     -     |  Y   | -                    | 필터링용 메타데이터 (출처 테이블, project_id, session_id 등) |
| `embedding`   | `VECTOR(1024)` |     -     |  Y   | -                    | 텍스트 임베딩 벡터                                           |

#### Indexes

| 인덱스명                        | 유형        | 대상                          | 목적                                                 |
| :------------------------------ | :---------- | :---------------------------- | :--------------------------------------------------- |
| `document_chunks_pkey`          | Primary Key | `id`                          | 기본키                                               |
| `idx_document_chunks_metadata`  | GIN         | `metadata`                    | JSONB 내부 필터링 속도 향상                          |
| `idx_document_chunks_embedding` | HNSW        | `embedding vector_cosine_ops` | 벡터 코사인 유사도 검색 최적화 (데이터 적재 후 생성) |

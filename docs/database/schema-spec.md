# 데이터베이스 설계 명세서 (Database Specification)

## 1. 개요

| 항목 | 내용 |
| :--- | :--- |
| **DBMS** | PostgreSQL 15+ |
| **Extensions** | `uuid-ossp` (식별자 생성), `vector` (pgvector 임베딩 검색) |

### 주요 특징 (Architecture Highlights)
* **B2B 멀티 테넌시 격리 구조:** 모든 기업 데이터와 매핑 규칙, 임시 시방서는 `org_id`를 기준으로 철저히 분리되어 타사 데이터 유출을 방지합니다.
* **하이브리드 RAG 이중화:** 전역 표준 문서(`documents_s3`)와 기업 커스텀 문서(`temp_documents`) 저장소를 분리하고, BGE-M3 모델에 맞춘 Dense/Sparse 벡터를 모두 지원합니다.
* **단일 진실 공급원(SSOT) 매핑 체계:** 현장의 비표준 은어/약어를 AI가 이해하는 단일 법적/표준 명칭(`standard_terms`)으로 강제 치환하는 무결성 맵핑을 구현했습니다.
* **과금 및 라이센스 추적:** C# 플러그인에서 접속하는 물리적 단말기(`devices`)와 토큰 사용량(`api_usage_logs`)을 일일 단위로 로깅하여 정확한 과금 근거를 확보합니다.

---

## 2. 테이블 목록 (Table Inventory)

| 그룹 | 테이블명 | 논리명 | 설명 |
| :--- | :--- | :--- | :--- |
| **Admin & B2B** | `system_admins` | 시스템 관리자 | 플랫폼 총괄 운영자 계정 |
| | `organizations` | 고객사 (기업) | B2B 서비스 가입 기업 기본 정보 |
| **Billing & Auth**| `licenses` | API 라이선스 | 기업별 C# 플러그인 접속용 인증 키 |
| | `payments` | 결제 이력 | 구독 플랜 결제 및 갱신 내역 |
| | `api_usage_logs`| API 사용 로그 | 일자/라이센스별 토큰 소비량 및 호출 횟수 |
| **Interaction** | `devices` | 등록 단말기 | 라이센스가 적용된 실제 PC(HW) 정보 |
| | `chat_sessions` | 채팅 세션 | 도메인별 대화방, Rolling 요약 메모리 (`summary_text` + `recent_chat`) |
| | `chat_messages` | 개별 대화 메시지 | 사용자 발화 및 AI 도구 호출 로그 (tool_calls, active_object_ids TEXT) |
| **Hybrid RAG** | `documents_s3` | 전역 문서 | 법규, 규격 등 모든 조직이 공유하는 문서 메타데이터 |
| | `document_chunks` | 전역 문서 청크 | 전역 문서의 하이브리드 RAG용 벡터/텍스트 데이터 |
| | `temp_documents`| 임시 문서 (기업용)| 특정 기업이 업로드한 보안 문서 (기간 만료 시 파기) |
| | `temp_document_chunks`| 임시 문서 청크 | 임시 문서의 하이브리드 RAG용 벡터/텍스트 데이터 |
| **Semantic** | `standard_terms` | 표준 용어 마스터 | AI가 인지하는 단일 공식 명칭 및 법적 근거 (SSOT) |
| | `mapping_rules` | 사용자 매핑 규칙 | 기업별 현장 은어를 표준 용어에 1:N으로 연결 |
| **CAD Review** | `cad_entities` | 도면 객체 스냅샷 | 검토 시점의 도면 객체 기하 정보 및 벡터 |
| | `review_results` | AI 검토 결과 / 수정 대기열 | 탐지된 위반 사항, 심각도, 수정 파라미터 및 HITL 상태 관리 |

---


## 3. 테이블 상세 명세

### 1) Admin & B2B (시스템 관리 및 고객사)

#### 3.1. `system_admins` (시스템 관리자)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 관리자 고유 식별자 |
| `email` | `VARCHAR(255)` | - | N | - | 로그인 이메일 (UNIQUE) |
| `password_hash` | `TEXT` | - | N | - | 비밀번호 해시 |
| `role` | `VARCHAR(50)` | - | Y | `'super_admin'` | 권한 등급 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 계정 생성 일시 |

#### 3.2. `organizations` (고객사/기업)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 기업 고유 식별자 |
| `company_name` | `VARCHAR(200)` | - | N | - | 기업명 |
| `admin_email` | `VARCHAR(255)` | - | N | - | 기업 최고 관리자 계정 (UNIQUE) |
| `password_hash` | `TEXT` | - | N | - | 관리자 비밀번호 해시 |
| `plan` | `VARCHAR(20)` | - | N | `'basic'` | 구독 플랜 (basic, enterprise) |
| `max_seats` | `INT` | - | Y | - | 허용 최대 PC 대수 |
| `daily_request_limit`| `INT` | - | Y | `10000` | 일일 최대 API 호출 제한량 |
| `business_reg_number`| `VARCHAR(50)` | - | Y | - | 사업자등록번호 |
| `business_reg_s3_url`| `TEXT` | - | Y | - | 사업자등록증 사본 URL |
| `verification_status`| `VARCHAR(20)` | - | N | `'pending'` | 인증 상태 |
| `verified_by` | `UUID` | FK | Y | - | 인증 처리한 system_admins(id) |
| `verified_at` | `TIMESTAMPTZ` | - | Y | - | 인증 일시 |
| `is_active` | `BOOLEAN` | - | N | `true` | 기업 계정 활성화 여부 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 가입 일시 |

---

### 2) Billing & Auth (결제, 인증 및 과금 로깅)

#### 3.3. `licenses` (API 라이센스)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 라이센스 식별자 |
| `org_id` | `UUID` | FK | N | - | 소속 기업 (organizations.id) |
| `api_key` | `VARCHAR(64)` | - | N | - | C# 인증용 발급 키 (UNIQUE) |
| `status` | `VARCHAR(20)` | - | N | `'active'` | 상태 (active, revoked, expired) |
| `starts_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 사용 시작일 |
| `expires_at` | `TIMESTAMPTZ` | - | Y | - | 만료 예정일 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 키 발급 일시 |

#### 3.4. `payments` (결제 이력)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 결제 고유 식별자 |
| `org_id` | `UUID` | FK | N | - | 결제 기업 (organizations.id) |
| `plan_name` | `VARCHAR(20)` | - | N | - | 결제 플랜명 |
| `seats` | `INT` | - | Y | - | 구매 라이센스 수량 |
| `amount` | `DECIMAL(12,2)`| - | N | - | 결제 금액 |
| `pg_transaction_id`| `VARCHAR(100)` | - | Y | - | PG사 거래 번호 |
| `status` | `VARCHAR(20)` | - | N | `'pending'` | 결제 상태 |
| `generated_license_id`| `UUID`| FK | Y | - | 발급된 라이센스 (licenses.id) |
| `billing_period_start`| `TIMESTAMPTZ`| - | Y | - | 구독 보장 시작일 |
| `billing_period_end` | `TIMESTAMPTZ`| - | Y | - | 구독 보장 종료일 |
| `completed_at` | `TIMESTAMPTZ` | - | Y | - | 실제 결제 완료 일시 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 결제 생성 일시 |

#### 3.5. `api_usage_logs` (API 사용 로그)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 로그 고유 식별자 |
| `org_id` | `UUID` | FK | N | - | organizations.id |
| `license_id` | `UUID` | FK | N | - | licenses.id |
| `date_dt` | `DATE` | - | N | `CURRENT_DATE` | 집계 기준 일자 |
| `total_requests` | `INT` | - | Y | `0` | 해당 일자 API 총 호출 횟수 |
| `total_tokens_used`| `INT` | - | Y | `0` | 해당 일자 소모 토큰 총합 |
| `updated_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 최근 업데이트 일시 |

> **인덱스 제약 조건:** `UNIQUE(license_id, date_dt)` 로 일자별 단일 로우 보장.

---

### 3) Interaction (클라이언트 연동 및 채팅)

#### 3.6. `devices` (등록 단말기)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 단말기 내부 식별자 |
| `license_id` | `UUID` | FK | N | - | 사용 중인 라이센스 (licenses.id) |
| `machine_id` | `VARCHAR(128)` | - | N | - | PC 고유 식별값 (HW 정보 등) |
| `hostname` | `VARCHAR(100)` | - | Y | - | PC 네트워크 이름 |
| `os_user` | `VARCHAR(100)` | - | Y | - | OS 로그인 유저명 |
| `is_active` | `BOOLEAN` | - | N | `true` | 활성/차단 상태 |

#### 3.7. `chat_sessions` (채팅 세션)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 세션 고유 식별자 |
| `device_id` | `UUID` | FK | N | - | 단말기 ID (devices.id) |
| `domain_type` | `VARCHAR(20)` | - | N | - | 대화 도메인 (arch, elec, fire, pipe) |
| `session_title` | `VARCHAR(200)` | - | Y | - | UI 노출용 자동 생성 제목 |
| `summary_text` | `TEXT` | - | Y | `''` | 누적 대화 요약 (5턴 초과 시 LLM 압축) |
| `recent_chat` | `TEXT` | - | Y | `''` | 최근 5턴 원문 대화 (턴 구분자: `\n\n---\n\n`) |
| `langgraph_thread_id`| `VARCHAR(100)` | - | Y | - | 에이전트 워크플로우 상태 추적 스레드 ID |
| `expires_at` | `TIMESTAMPTZ` | - | Y | - | 세션 만료 시간 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 세션 생성 시간 |
| `updated_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 마지막 대화/업데이트 시간 |

> **메모리 전략:** `recent_chat`에 최신 5턴 원문을 보관하고, 6번째 턴부터 가장 오래된 1턴을 LLM이 2~3문장으로 요약하여 `summary_text`에 누적합니다. LLM 프롬프트에는 `summary_text`(누적 요약) + `recent_chat`(최근 원문) 순서로 결합하여 주입합니다.

#### 3.8. `chat_messages` (개별 대화 메시지)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 메시지 고유 식별자 |
| `session_id` | `UUID` | FK | N | - | 소속 세션 (chat_sessions.id) |
| `role` | `VARCHAR(20)` | - | N | - | 작성자 (user, assistant, tool, system) |
| `content` | `TEXT` | - | N | - | 텍스트 내용 |
| `agent_name` | `VARCHAR(50)` | - | Y | - | 응답을 생성한 특정 에이전트 이름 |
| `tool_calls` | `TEXT` | - | Y | - | 에이전트 도구 호출 내역 (JSON 직렬화 문자열) |
| `tool_call_id` | `VARCHAR(100)` | - | Y | - | LLM 도구 호출 시 매핑되는 고유 ID |
| `approval_status` | `VARCHAR(20)` | - | Y | - | 도구 실행 사용자 승인 상태 |
| `active_object_ids`| `TEXT` | - | Y | - | CAD 내 선택된 객체 ID 목록 (JSON 직렬화 문자열) |
| `token_count` | `INT` | - | Y | `0` | 해당 턴 소모 토큰 |
| `metadata` | `TEXT` | - | Y | - | 기타 메타데이터 (JSON 직렬화 문자열) |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 메시지 생성 시간 |

---

### 4) Hybrid RAG (임베딩 및 문서 지식 베이스)

#### 3.9. `documents_s3` (전역 문서 메타데이터)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 전역 문서 식별자 |
| `file_name` | `VARCHAR(255)` | - | N | - | S3에 업로드된 원본 파일명 |
| `s3_url` | `TEXT` | - | N | - | 원본 파일 경로 |
| `file_type` | `VARCHAR(50)` | - | Y | - | 확장자 (pdf, docx) |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 생성 시간 |

#### 3.10. `document_chunks` (전역 문서 청크)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 청크 식별자 |
| `document_id` | `UUID` | FK | N | - | 원본 문서 (ON DELETE CASCADE) |
| `chunk_index` | `INT` | - | Y | - | 순서 인덱스 |
| `content` | `TEXT` | - | N | - | 추출된 텍스트 원문 |
| `domain` | `VARCHAR(50)` | - | Y | - | 소속 도메인 (필터링 용도) |
| `doc_name` | `VARCHAR(200)` | - | Y | - | 추출된 원본 문서명 |
| `category` | `VARCHAR(50)` | - | Y | - | 카테고리 (대분류/중분류 등) |
| `section_id` | `VARCHAR(50)` | - | Y | - | 조항 번호 (예: KDS 31-10) |
| `effective_date` | `DATE` | - | Y | - | 해당 규격/문서의 유효 일자 |
| `chunk_type` | `VARCHAR(50)` | - | Y | - | 청크 종류 (text, table, image 등) |
| `dense_embedding`| `VECTOR(1024)` | - | Y | - | BGE-M3 Dense 벡터 |
| `sparse_embedding`| `JSONB` | - | Y | - | BGE-M3 Sparse 가중치 벡터 |

#### 3.11. `temp_documents` (기업 전용 커스텀 시방서)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 임시 문서 식별자 |
| `org_id` | `UUID` | FK | N | - | 소유 기업 (organizations.id) |
| `device_id` | `UUID` | FK | Y | - | 업로드한 PC 단말기 (devices.id) |
| `file_name` | `VARCHAR(255)` | - | N | - | 파일명 |
| `temp_s3_url` | `TEXT` | - | N | - | 임시 저장소 URL |
| `comment` | `TEXT` | - | Y | - | 업로드 시 입력한 비고/메모 |
| `status` | `VARCHAR(20)` | - | Y | `'pending'` | 벡터화 처리 상태 |
| `expires_at` | `TIMESTAMPTZ` | - | Y | - | 데이터 파기 기한 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 생성 시간 |

#### 3.12. `temp_document_chunks` (기업 전용 청크)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 청크 식별자 |
| `temp_document_id`| `UUID`| FK | N | - | 원본 임시 문서 (ON DELETE CASCADE) |
| `chunk_index` | `INT` | - | Y | - | 순서 인덱스 |
| `content` | `TEXT` | - | N | - | 추출된 텍스트 원문 |
| `domain` | `VARCHAR(50)` | - | Y | - | 도메인 |
| `doc_name` | `VARCHAR(200)` | - | Y | - | 문서명 |
| `category` | `VARCHAR(50)` | - | Y | - | 카테고리 |
| `section_id` | `VARCHAR(50)` | - | Y | - | 조항 번호 |
| `effective_date` | `DATE` | - | Y | - | 유효 일자 |
| `chunk_type` | `VARCHAR(50)` | - | Y | - | 청크 타입 |
| `dense_embedding`| `VECTOR(1024)` | - | Y | - | BGE-M3 Dense 벡터 |
| `sparse_embedding`| `JSONB` | - | Y | - | BGE-M3 Sparse 가중치 벡터 |

---

### 5) Semantic Standardization (용어 표준화 및 매핑)

#### 3.13. `standard_terms` (표준 용어 마스터)
AI 에이전트가 기준으로 삼는 단일 진실 공급원(SSOT)입니다.

| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 표준 용어 식별자 |
| `domain_type` | `VARCHAR(50)` | - | N | - | 적용 분야 (piping, electric 등) |
| `category` | `VARCHAR(100)` | - | N | - | 부품/설비 카테고리 |
| `standard_name` | `VARCHAR(255)` | - | N | - | 시스템 내 공식 명칭 (예: 게이트밸브) |
| `aliases` | `JSONB` | - | Y | - | 보편적 동의어 리스트 |
| `unit_type` | `VARCHAR(50)` | - | Y | - | 기본 스펙 단위 (kW, mm 등) |
| `legal_reference`| `VARCHAR(255)` | - | Y | - | 법적 근거 또는 규격 조항 |
| `is_active` | `BOOLEAN` | - | Y | `TRUE` | 사용 여부 |

> **인덱스:** `domain_type`, `standard_name` 트리 인덱스 및 `aliases` GIN 인덱스 지원.

#### 3.14. `mapping_rules` (기업 맞춤 사용자 매핑 규칙)
현장의 비표준 은어를 `standard_terms`로 치환하는 라우팅 테이블입니다.

| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 매핑 규칙 고유 식별자 |
| `org_id` | `UUID` | FK | N | - | 룰을 보유한 기업 (ON DELETE CASCADE) |
| `domain_type` | `VARCHAR(50)` | - | N | - | 해당 도메인 |
| `source_key` | `VARCHAR(255)` | - | N | - | 현장 입력 용어 (예: 사라게이트) |
| `standard_term_id`| `UUID` | FK | N | - | **연결될 표준 용어 (ON DELETE RESTRICT)** |
| `style_config` | `JSONB` | - | Y | - | C# 클라이언트 렌더링 스타일 메타데이터 |
| `is_active` | `BOOLEAN` | - | Y | `TRUE` | - |

#### 6) CAD Review (도면 검토 및 자동 수정)
업데이트된 **데이터베이스 설계 명세서**입니다. 기술적 검토에서 논의된 `bbox` 타입 변경(BOX), 공간 인덱스(GiST), 그리고 `review_results`의 심각도와 근거 문서 연결 컬럼을 모두 반영하여 수정했습니다.

---

## 3. 테이블 상세 명세 (신규 및 수정 섹션 중심)

### 6) CAD Review (도면 검토 및 자동 수정)

#### 6.1. `cad_entities` (도면 객체 스냅샷 및 벡터)
사용자가 검토를 요청한 도면의 기하학적 요소와 벡터 공간 데이터를 저장합니다.

| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `gen_random_uuid()` | 객체 고유 식별자 |
| `session_id` | `UUID` | FK | N | - | 추출된 채팅 세션 (ON DELETE CASCADE) |
| `handle` | `TEXT` | - | N | - | 오토캐드 고유 식별자 (C# 수정 타겟) |
| `entity_type` | `TEXT` | - | N | - | LINE, CIRCLE, INSERT 등 객체 타입 |
| `layer_name` | `TEXT` | - | Y | - | 소속 레이어 명칭 |
| **`bbox`** | **`BOX`** | - | Y | - | **공간 검색용 기하학 타입 (GiST 인덱스 적용)** |
| `properties` | `JSONB` | - | Y | - | 상세 속성 (좌표, 텍스트 내용 등) |
| `embedding` | `VECTOR(1024)`| - | Y | - | BGE-M3 모델 기반 객체 특징 벡터 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 생성 일시 |

> **인덱스:** `idx_cad_entities_bbox` (GiST), `idx_cad_entities_session_handle` (Composite)

#### 6.2. `review_results` (AI 검토 위반 사항 및 수정 대기열)
AI가 탐지한 법규/표준 위반 사항과 자동 수정 파라미터를 관리하는 HITL(Human-in-the-Loop) 대기열입니다.
`PendingFix` 목록이 이 테이블에 영속 저장되며, 사용자가 수정 버튼을 클릭하기 전까지 `PENDING` 상태로 대기합니다.

| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `gen_random_uuid()` | 위반 사항 고유 식별자 (fix_id) |
| `session_id` | `UUID` | FK | N | - | 소속 세션 (ON DELETE CASCADE) |
| `target_handle` | `TEXT` | - | N | - | 위반 설비 ID (equipment_id, cad_entities.handle 연계) |
| `violation_type` | `TEXT` | - | N | - | 위반 종류 (이격거리, 레이어 등) |
| `violation_level` | `VARCHAR(20)` | - | N | `'WARNING'` | 심각도 (CRITICAL, WARNING, INFO) |
| `reference_chunk_id` | `UUID` | FK | Y | - | 위반 근거 전역 규정 문서 (document_chunks.id) |
| `description` | `TEXT` | - | Y | - | 구체적인 위반 내용 및 근거 조항 설명 |
| `action` | `VARCHAR(100)` | - | Y | `''` | 수정 동작 유형 (slope_adjust, layer_fix 등) |
| `proposed_fix` | `TEXT` | - | Y | - | C# 플러그인 실행용 수정 파라미터 (JSON 직렬화 문자열) |
| `status` | `VARCHAR(20)` | - | N | `'PENDING'` | 처리 상태 (아래 상태 흐름 참고) |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 발견 일시 |
| `updated_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 상태 변경 등 최근 업데이트 일시 |

**status 상태 흐름:**
```
PENDING → CONFIRMED → APPLIED
        ↘ REJECTED
```
| 상태 | 의미 |
| :--- | :--- |
| `PENDING` | AI 검토 완료, 사용자 확인 대기 |
| `CONFIRMED` | 사용자가 선택한 수정 항목, ActionAgent 실행 대기 |
| `APPLIED` | ActionAgent가 C# 플러그인으로 수정 완료 |
| `REJECTED` | 사용자가 선택하지 않아 폐기된 항목 |

> **인덱스:** `idx_review_results_level`, `idx_review_results_session_status`

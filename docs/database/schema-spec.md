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
* **Seat Add-on / Plan Upgrade 과금 모델:** 상위 요금제 강제 업그레이드 없이 현재 플랜을 유지하면서 시트(단말기)를 추가 구매할 수 있으며, 플랜 업그레이드 시에도 남은 기간에 대한 차액만 일할 계산하여 청구합니다. 모든 결제 이력은 `payments.payment_type`으로 구분되어 단일 테이블에 저장됩니다.
* **요금제 마스터 분리:** 플랜별 가격·시트·한도 정보를 `subscription_plans` 테이블에서 관리합니다. 가격 인상·프로모션 시 코드 변경 없이 DB 레코드만 수정하면 됩니다.
* **실시간 사용량 관리:** 한도(`organizations.daily_*_limit`)와 사용량(`api_usage_logs`)을 분리하여 관리합니다. 매 API 요청 시 `api_usage_logs`에 집계하고 한도 초과 여부를 체크합니다.

---

## 2. 테이블 목록 (Table Inventory)

| 그룹 | 테이블명 | 논리명 | 설명 |
| :--- | :--- | :--- | :--- |
| **Admin & B2B** | `system_admins` | 시스템 관리자 | 플랫폼 총괄 운영자 계정 |
| | `organizations` | 고객사 (기업) | B2B 서비스 가입 기업 기본 정보 |
| **Billing & Auth**| `subscription_plans` | 요금제 마스터 | 플랜별 가격·시트·한도 정보 (하드코딩 대체) |
| | `licenses` | API 라이선스 | 기업별 C# 플러그인 접속용 인증 키 |
| | `payments` | 결제 이력 | 정기구독·시트추가·플랜업그레이드 결제 이력 |
| | `api_usage_logs`| API 사용 로그 | 일자/라이센스별 API 호출 횟수 및 토큰 소비량 |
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
| `plan` | `VARCHAR(20)` | - | N | `'basic'` | 구독 플랜 등급 (basic, pro, enterprise). **기능적 접근 권한**을 의미하며 결제 금액과 1:1로 고정되지 않음 |
| `max_seats` | `INT` | - | Y | - | 허용 최대 단말기 수. 정기 구독 기본 제공분 + seat_addon 누적분의 합. Add-on 결제 성공 시 백엔드가 즉시 UPDATE |
| `daily_request_limit`| `INT` | - | Y | `10000` | 일일 최대 API 호출 횟수. 동적 공식: `기본제공량 + (max_seats × 시트당추가량)` |
| `daily_token_limit` | `INT` | - | Y | `NULL` | 일일 토큰 소모 상한 (AI 비용 안전장치). NULL = 무제한 |
| `business_reg_number`| `VARCHAR(50)` | - | Y | - | 사업자등록번호 |
| `business_reg_s3_url`| `TEXT` | - | Y | - | 사업자등록증 사본 URL |
| `verification_status`| `VARCHAR(20)` | - | N | `'pending'` | 인증 상태 |
| `verified_by` | `UUID` | FK | Y | - | 인증 처리한 system_admins(id) |
| `verified_at` | `TIMESTAMPTZ` | - | Y | - | 인증 일시 |
| `is_active` | `BOOLEAN` | - | N | `true` | 기업 계정 활성화 여부 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 가입 일시 |

---

### 2) Billing & Auth (결제, 인증 및 과금 로깅)

#### 3.3. `subscription_plans` (요금제 마스터)
플랜별 가격·시트·한도를 DB에서 관리합니다. 백엔드는 업그레이드 차액 계산 시 이 테이블을 조회합니다.

| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `plan_code` | `VARCHAR(20)` | PK | N | - | 플랜 고유 코드 (예: `basic`, `pro_yearly`). `organizations.plan`과 일치 |
| `plan_name` | `VARCHAR(50)` | - | N | - | UI 표시명 (예: "프로 연간 구독") |
| `billing_cycle` | `VARCHAR(20)` | - | N | `'yearly'` | 결제 주기 (`monthly` / `yearly`) |
| `base_price` | `DECIMAL(12,2)` | - | N | - | 기본 구독 요금 (원화) |
| `base_seats` | `INT` | - | N | - | 기본 제공 PC(시트) 수 |
| `addon_price_per_seat` | `DECIMAL(12,2)` | - | N | - | 추가 시트 1개당 연 단가 (일할 계산 기준) |
| `daily_request_limit` | `INT` | - | N | `10000` | 플랜 기본 일일 API 호출 한도 |
| `daily_token_limit` | `INT` | - | Y | `NULL` | 플랜 기본 일일 토큰 한도 (NULL = 무제한) |
| `per_seat_request_bonus` | `INT` | - | N | `500` | 시트 1개 추가/업그레이드 시 일일 요청 한도 증가분 |
| `is_active` | `BOOLEAN` | - | N | `true` | 현재 판매 중인 요금제 여부 |

> **활용:** Basic → Pro 업그레이드 시 백엔드가 두 플랜의 `base_price`를 조회해 `(Pro요금 − Basic요금) × (남은일수/구독일수)` 공식으로 차액을 자동 계산합니다.

#### 3.5. `licenses` (API 라이센스)
| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 라이센스 식별자 |
| `org_id` | `UUID` | FK | N | - | 소속 기업 (organizations.id) |
| `api_key` | `VARCHAR(64)` | - | N | - | C# 인증용 발급 키 (UNIQUE) |
| `status` | `VARCHAR(20)` | - | N | `'active'` | 상태 (active, revoked, expired) |
| `starts_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 사용 시작일 |
| `expires_at` | `TIMESTAMPTZ` | - | Y | - | 만료 예정일 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 키 발급 일시 |

#### 3.6. `payments` (결제 이력)

> **과금 모델:** 정기 구독·시트 추가·플랜 업그레이드 세 가지 결제 유형을 `payment_type`으로 구분하여 단일 테이블에 저장합니다.

| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 결제 고유 식별자 |
| `org_id` | `UUID` | FK | N | - | 결제 기업 (organizations.id) |
| `plan_name` | `VARCHAR(20)` | - | N | - | 결제 플랜명 (pro, enterprise 등) |
| `payment_type` | `VARCHAR(20)` | - | N | `'subscription'` | 결제 유형: `subscription`(정기 갱신) / `seat_addon`(시트 추가) / `plan_upgrade`(플랜 업그레이드 차액) |
| `seats` | `INT` | - | Y | - | **해당 결제 시점 기업 총 보유 시트 수** (기본 + 누적 Add-on 합산) |
| `added_seats` | `INT` | - | Y | `NULL` | 순수 추가 시트 수. `seat_addon` 전용 / 업그레이드 시 기본 시트 차이 기록 |
| `proration_days` | `INT` | - | Y | `NULL` | 일할 계산 기준 남은 일수. `seat_addon` / `plan_upgrade` 전용 |
| `amount` | `DECIMAL(12,2)`| - | N | - | 실제 청구 금액 (원화 기준) |
| `payment_method` | `VARCHAR(50)` | - | Y | - | 결제 수단 |
| `pg_provider` | `VARCHAR(50)` | - | Y | - | PG사 (토스페이먼츠, 아임포트 등) |
| `pg_transaction_id`| `VARCHAR(100)` | - | Y | - | PG사 거래 번호 |
| `status` | `VARCHAR(20)` | - | N | `'pending'` | 결제 상태 (pending / completed / failed / refunded) |
| `generated_license_id`| `UUID`| FK | Y | - | 발급된 라이센스 (licenses.id). 신규 구독 시에만 사용 |
| `billing_period_start`| `TIMESTAMPTZ`| - | Y | - | 구독 보장 시작일 |
| `billing_period_end` | `TIMESTAMPTZ`| - | Y | - | 구독 보장 종료일 |
| `completed_at` | `TIMESTAMPTZ` | - | Y | - | 실제 결제 완료 일시 |
| `created_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 결제 생성 일시 |

> **제약 조건:**
> - `CHECK (payment_type IN ('subscription', 'seat_addon', 'plan_upgrade'))`
> - `CHECK (payment_type = 'subscription' OR (added_seats IS NOT NULL AND proration_days IS NOT NULL))`
>   — `seat_addon` / `plan_upgrade` 시 `added_seats`, `proration_days` 필수

##### 결제 시나리오 예시

**① 시트 추가 구매 (중간 일할 계산)**

```
상황: Pro 10시트 연 구독(1월 1일 ~ 12월 31일) 이용 중, 7월 1일에 1시트 추가
      추가 시트 단가: 연 120,000원 / proration_days: 184일 (7월 1일 ~ 12월 31일)
      청구 금액: 120,000 × (184 / 365) ≈ 60,493원

INSERT INTO payments VALUES (
    ...,
    payment_type   = 'seat_addon',
    seats          = 11,       -- 기존 10 + 추가 1
    added_seats    = 1,
    proration_days = 184,
    amount         = 60493
);
-- 동시에: UPDATE organizations SET max_seats = 11 WHERE id = :org_id
```

**② 다음 연도 정기 갱신 (총 시트 기준 일괄 청구)**

```
상황: 1월 1일 자동 갱신. 보유 시트 = 11 (기본 10 + 추가 1)
      플랜 기본: 1,200,000원 / 추가 시트 연 단가: 120,000원
      총 청구: 1,200,000 + (1 × 120,000) = 1,320,000원

INSERT INTO payments VALUES (
    ...,
    payment_type   = 'subscription',
    seats          = 11,
    added_seats    = NULL,
    proration_days = NULL,
    amount         = 1320000
);
```

**③ 플랜 업그레이드 차액 결제 (Basic → Pro)**

```
상황: Basic(연 600,000원, 5시트) 구독 15일 경과 후 Pro(연 1,200,000원, 10시트)로 업그레이드
      남은 기간: 350일 / 구독 기간: 365일

계산:
  Basic 미사용분 환불 가치 = 600,000 × (350/365) ≈ 575,342원
  Pro 남은 기간 사용 가치  = 1,200,000 × (350/365) ≈ 1,150,685원
  실제 청구 차액           = 1,150,685 − 575,342 = 575,343원

-- subscription_plans 조회로 자동 계산 (하드코딩 없음)
SELECT base_price FROM subscription_plans WHERE plan_code IN ('basic', 'pro_yearly');

INSERT INTO payments VALUES (
    ...,
    payment_type   = 'plan_upgrade',
    plan_name      = 'pro_yearly',      -- 변경 후 플랜
    seats          = 10,                -- Pro 기본 시트
    added_seats    = 5,                 -- Pro 기본(10) − Basic 기본(5)
    proration_days = 350,
    amount         = 575343
);
-- 동시에:
UPDATE organizations
SET   plan                = 'pro_yearly',
      max_seats           = 10,
      daily_request_limit = 10000 + (10 * 500),   -- subscription_plans 값 기반
      daily_token_limit   = NULL
WHERE id = :org_id;
```

#### 3.7. `api_usage_logs` (API 사용 로그)

> **설계 원칙:** 한도(`organizations.daily_*_limit`)와 사용량(`api_usage_logs`)을 분리합니다.
> - **한도**: `organizations` 테이블에 상주 — 빠른 읽기
> - **사용량**: `api_usage_logs`에 집계 — UPSERT 기반 정확한 누적
> - **실시간 체크**: 각 API 요청마다 아래 쿼리로 한도 초과 여부 판단

```sql
-- 오늘 조직 단위 사용량 집계 (org_id + date_dt 인덱스로 O(1))
SELECT COALESCE(SUM(total_requests), 0)    AS used_requests,
       COALESCE(SUM(total_tokens_used), 0) AS used_tokens
FROM   api_usage_logs
WHERE  org_id  = :org_id
  AND  date_dt = CURRENT_DATE;
```

| 컬럼명 | 데이터 타입 | PK/FK | Null | Default | 설명 |
| :--- | :--- | :---: | :--: | :--- | :--- |
| `id` | `UUID` | PK | N | `uuid_generate_v4()` | 로그 고유 식별자 |
| `org_id` | `UUID` | FK | N | - | organizations.id |
| `license_id` | `UUID` | FK | N | - | licenses.id |
| `date_dt` | `DATE` | - | N | `CURRENT_DATE` | 집계 기준 일자 |
| `total_requests` | `INT` | - | Y | `0` | 해당 일자 API 총 호출 횟수 |
| `total_tokens_used`| `INT` | - | Y | `0` | 해당 일자 소모 토큰 총합 |
| `updated_at` | `TIMESTAMPTZ` | - | N | `CURRENT_TIMESTAMP` | 최근 업데이트 일시 |

> **인덱스:**
> - `UNIQUE (license_id, date_dt)` — 라이선스 단위 일별 단건 보장 (UPSERT 기준키)
> - `INDEX (org_id, date_dt)` — 조직 단위 실시간 집계 쿼리 최적화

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

---

## 4. 과금 비즈니스 로직 (Billing Business Logic)

### 4.1 개요: 3가지 결제 유형과 테이블 역할

```
subscription_plans      → 가격 마스터 (하드코딩 대체, 차액 계산 기준)
organizations.plan      → 기능 제어 (어떤 기능을 쓸 수 있나)
organizations.max_seats → 접속 제어 (몇 명이 동시에 쓸 수 있나)
organizations.daily_*_limit → 사용 한도 (얼마나 쓸 수 있나)
api_usage_logs          → 사용량 집계 (오늘 얼마나 썼나)
payments                → 회계 기록 (언제 얼마를 냈나)
```

| `payment_type` | 언제 발생 | `organizations` 변경 |
| :--- | :--- | :--- |
| `subscription` | 연간 자동 갱신 | 변경 없음 (이미 올바른 상태) |
| `seat_addon` | 같은 플랜 내 시트 추가 | `max_seats += added_seats`, `daily_request_limit` 재산정 |
| `plan_upgrade` | 상위 플랜으로 변경 | `plan`, `max_seats`, `daily_request_limit`, `daily_token_limit` 갱신 |

### 4.2 단말기 접속 제한 로직

장치 인증 시 백엔드가 다음을 체크합니다.

```python
active_device_count = SELECT COUNT(*) FROM devices
                      WHERE license_id = :license_id AND is_active = TRUE

if active_device_count >= organization.max_seats:
    raise HTTP 403  # 시트 초과
```

- **api_key는 새로 발급하지 않습니다.** 기존 키를 기업 내 공용으로 사용합니다.

### 4.3 API 한도 동적 산정 (subscription_plans 기반)

시트 추가·플랜 업그레이드 성공 시 `subscription_plans`를 조회하여 한도를 재산정하고 `organizations`에 UPDATE합니다.

```python
# subscription_plans 에서 플랜 정보 조회 (하드코딩 없음)
plan = SELECT * FROM subscription_plans WHERE plan_code = :plan_code

new_daily_request_limit = plan.daily_request_limit + (new_max_seats * plan.per_seat_request_bonus)

UPDATE organizations
SET   max_seats           = :new_max_seats,
      daily_request_limit = :new_daily_request_limit,
      daily_token_limit   = plan.daily_token_limit   -- 플랜 기본값 반영 (NULL = 무제한)
WHERE id = :org_id;
```

### 4.4 실시간 사용량 체크 로직

매 API 요청 진입 시 아래 순서로 처리합니다.

```
① api_usage_logs 에서 오늘 org 누적 집계 조회
   SELECT SUM(total_requests), SUM(total_tokens_used)
   WHERE org_id = :org_id AND date_dt = CURRENT_DATE

② organizations.daily_request_limit 와 비교
   if used_requests >= daily_request_limit → HTTP 429 (요청 한도 초과)

③ organizations.daily_token_limit 가 NULL 이 아니면 토큰도 비교
   if used_tokens >= daily_token_limit → HTTP 429 (토큰 한도 초과)

④ 요청 처리 후 api_usage_logs UPSERT
   INSERT INTO api_usage_logs (org_id, license_id, date_dt, total_requests, total_tokens_used)
   VALUES (:org_id, :license_id, CURRENT_DATE, 1, :tokens)
   ON CONFLICT (license_id, date_dt)
   DO UPDATE SET total_requests    = total_requests + 1,
                 total_tokens_used = total_tokens_used + EXCLUDED.total_tokens_used,
                 updated_at        = NOW();
```

> **왜 `organizations`에 usage 컬럼을 추가하지 않는가:**  
> 동시 접속 시 동일 로우에 UPDATE 충돌이 발생하고, 자정 리셋 스케줄러가 필요해집니다.  
> `api_usage_logs` UPSERT + `(org_id, date_dt)` 인덱스로 충분히 빠릅니다.

### 4.5 마이그레이션 파일 목록

| 파일 | 내용 |
| :--- | :--- |
| [`backend/sql/seat_addon_billing_migration.sql`](../backend/sql/seat_addon_billing_migration.sql) | `payments` — `payment_type` / `added_seats` / `proration_days` 추가, `organizations` — `daily_token_limit` 추가 |
| [`backend/sql/plan_upgrade_migration.sql`](../backend/sql/plan_upgrade_migration.sql) | `subscription_plans` 테이블 신규 생성 + 초기 데이터, `payments.payment_type` CHECK에 `'plan_upgrade'` 추가, `api_usage_logs` 인덱스 추가 |

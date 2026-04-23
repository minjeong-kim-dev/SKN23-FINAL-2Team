# Word 서류 기입 가이드 — 도메인 분류기

> 이 파일은 아래 두 Word 양식 서류를 실제로 채울 내용을 섹션별로 정리한 것이다.
> 진행 순서·트러블슈팅·성능 개선 과정을 심사위원이 눈으로 볼 수 있게 구성했다.
>
> - **서류 A**: `[양식] 2.데이터 전처리_인공지능 학습 결과서_팀명.docx의 사본`
> - **서류 B**: `[양식] 2.데이터 전처리_학습된 인공지능 모델_팀명.docx의 사본`
>
> 참고: 수치·코드 원본은 `서류작성_내용정리.md`에 있다.

---

## 이미지 생성 방법

**노트북 전체 실행 후** 마지막 셀에 아래 코드 1줄 추가해서 실행:

```python
exec(open("../notebooks/generate_report_images.py").read())
```

또는 노트북 커널에서 직접 실행:

```bash
cd /Users/gimdabin/SKN23-FINAL-2TEAM
conda run -n final_env python notebooks/generate_report_images.py
```

생성 위치: `docs/classifier/figures/final/IMG-01_eda.png` ~ `IMG-10_pipeline_diagram.png`

---

## 이미지 목록 (IMG-01 ~ IMG-10)

| 번호       | 파일명                                   | 내용                                                                   | 생성 방법                              |
| ---------- | ---------------------------------------- | ---------------------------------------------------------------------- | -------------------------------------- |
| **IMG-01** | `IMG-01_eda.png`                         | 도메인별 파일 수 막대 + 레이어/엔티티 수 박스플롯 (원본 435개 기준)    | 자동 생성 (json_records 변수 필요)     |
| **IMG-02** | `IMG-02_feature_timeline.png`            | 피처 38→58→74→85차원 단계별 Test Macro F1 막대 그래프 (성능 개선 과정) | 자동 생성 (일부 고정값)                |
| **IMG-03** | `IMG-03_cv_vs_test.png`                  | 6개 모델 CV vs 테스트셋 Macro F1 비교 — CatBoost 압도적 1위            | 자동 생성 (cv_results, test_results)   |
| **IMG-04** | `IMG-04_confusion_matrix_catboost.png`   | CatBoost 혼동 행렬 (절댓값 + 비율, 소방→배관 오분류 빨강 테두리)       | 자동 생성 (best_model, X_test)         |
| **IMG-05** | `IMG-05_feature_importance_catboost.png` | CatBoost 피처 중요도 Top 20 (그룹별 색상 구분)                         | 자동 생성 (best_model)                 |
| **IMG-06** | `IMG-06_roc_curves.png`                  | ROC 커브 4클래스 OvR + 도메인별 AUC (Macro AUC=0.9956)                 | 자동 생성 (predict_proba CV)           |
| **IMG-07** | `IMG-07_per_class_f1.png`                | 도메인별 F1 바 차트 — arch 최고(0.9802), pipe 최저(0.9300) + 원인 설명 | 자동 생성 (per_class_f1)               |
| **IMG-08** | `IMG-08_cv_boxplot.png`                  | 6개 모델 CV Macro F1 + Accuracy 박스플롯 (CatBoost 빨강 하이라이트)    | 자동 생성 (cv_results)                 |
| **IMG-09** | `IMG-09_version_comparison.png`          | 74차원 vs 85차원 전체/도메인별 F1 비교 (0.8074 → 0.9567 개선)          | 자동 생성 (version_comparison 셀 변수) |
| **IMG-10** | `IMG-10_pipeline_diagram.png`            | CAD JSON → 피처추출(85차원) → Pipeline → 확률 출력 구조도              | 자동 생성 (matplotlib)                 |

---

## 서류 A: 인공지능 학습 결과서

양식에 5개 표가 있다.

---

### [표 1] 비교 모델 (TABLE 0 — 3행×3열)

원본 양식은 BERT/BiLSTM 2개 비교. **행을 추가해서 6개 전체 작성.**

| 모델명                  | 알고리즘 유형                    | 선택 배경 및 특징                                                                   |
| ----------------------- | -------------------------------- | ----------------------------------------------------------------------------------- |
| **CatBoost** ★최종 선정 | 대칭 트리 기반 그래디언트 부스팅 | 소규모 데이터 과적합 억제, CV std 최소, CV Macro F1 0.9567로 6개 모델 중 압도적 1위 |
| RandomForest            | 배깅 기반 결정 트리 앙상블       | CatBoost 대비 CV F1 낮고 테스트셋 일반화 능력 열세                                  |
| GradientBoosting        | 순차 트리 부스팅 (sklearn)       | ROC-AUC 높으나 소규모 데이터에서 CatBoost에 모든 지표 역전됨                        |
| SVM (RBF)               | 커널 기반 초평면 분류            | CV fold 간 분산이 커서 안정성 부족                                                  |
| LogisticRegression      | 선형 다중분류                    | 기준선(baseline) 역할, 비선형 경계 학습 불가로 최하위권                             |
| MLP                     | 2-layer 신경망                   | 데이터 증강(1000개) 이후 개선됐으나 CatBoost 대비 여전히 열세                       |

> 표 **아래**에 **IMG-03** 삽입
> → 6개 모델 CV vs 테스트셋 비교 — CatBoost가 두 지표 모두 압도적 1위임을 시각화

**표 아래 서술:**

```
처음에는 합성 데이터(2,000개)와 실제 도면(224개)을 혼합해 학습했을 때
CV 정확도 99%+가 나왔다. 그러나 실제 도면만 별도로 테스트하자 0.6대로
급락했다. 원인은 "합성 데이터 생성 규칙 = 키워드 피처 설계 규칙"이라는
데이터 누수(Leakage)였다.

합성 데이터를 전면 폐기하고 실제 도면 435개만으로 6개 모델 비교를 진행했다.
이후 전략을 바꿔 실제 도면을 기반으로 한 데이터 증강(1,000개)을 적용하고
85차원 피처로 재학습한 결과, CatBoost CV Macro F1 0.9567을 달성했다.
```

---

### [표 2] 모델 구조 (TABLE 1 — 4행×3열)

원본 양식의 Embedding/Encoder/Classification Head를 우리 모델 3계층으로 매핑.

| 계층                   | 구성 요소                                        | 상세 설명                                                                                                                                                                                                                                                                                        |
| ---------------------- | ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Feature Extraction** | `extract_features(cad_json)` → 85차원 numpy 벡터 | CAD JSON → [A]엔티티 타입 비율(11) / [B]이진 존재(3) / [C]파생 비율(4) / [D]수치통계(4) / [E]unit 원핫(4) / [F-G]레이어명 길이·스타일(10) / [H]AIA 접두어(6) / [I-N]레이어 분포·속성·색상·기하(16) / [O]키워드 점수(8) / [P]TEXT 정규식(8) / [Q-T]소방·배관 구분 강화(9) / [U]SOLID·해치 구분(2) |
| **Preprocessing**      | `SimpleImputer → StandardScaler`                 | NaN(bbox=inf 유래) → 0 대체 후 Z-score 정규화                                                                                                                                                                                                                                                    |
| **Classification**     | `CatBoostClassifier → Softmax`                   | iterations=300, lr=0.05, depth=6. 4클래스 확률 출력 (arch/elec/fire/pipe)                                                                                                                                                                                                                        |

> 표 **위**에 **IMG-10** 삽입 → 전체 파이프라인 구조도 (85차원)
> 표 **아래**에 **IMG-02** 삽입 → 피처 차원 개선 과정 타임라인 (38→58→74→85)

**표 아래 피처 진화 서술:**

```
[1단계] 38차원 — 합성 데이터 leakage 이후 키워드 전면 제거, 구조적 통계만 사용
  단일 출처 224개: Test Macro F1 ≈ 0.71
  다출처 435개: 0.67로 하락 (회사별 스타일 차이로 신호 희석)

[2단계] 58차원 — AIA 접두어(A-/E-/F-/P-), 색상 다양성, 기하 통계 추가
  Test Macro F1 ≈ 0.74
  소방 F1 여전히 0.5 이하 — 배관과 구조적 유사성의 한계

[3단계] 74차원 — 레이어 키워드 가중 점수 + TEXT 정규식 비율 재도입
  실제 도면의 자연스러운 의미론적 신호 (합성 데이터 leakage와 다름)
  Test Macro F1 0.8074 달성 (목표 0.80 돌파)

[★최종] 85차원 — SOLID 엔티티 2차원 추가 + 데이터 증강(435→1,000개)
  CV Macro F1 0.9567 달성 — 74차원 대비 +0.15 p 개선
```

---

### [표 3] 하이퍼파라미터 (TABLE 2 — 9행×2열)

원본 양식 행: Epochs / Batch Size / Learning Rate / Optimizer / Loss Function 등.

| 항목                     | 값                                                                   |
| ------------------------ | -------------------------------------------------------------------- |
| 학습 데이터 수           | 1,000개 (435개 원본 + 데이터 증강, train 70% / test 30%, Stratified) |
| CV 전략                  | Stratified 10-Fold Cross Validation                                  |
| **iterations** (트리 수) | **300**                                                              |
| **learning_rate**        | **0.05** (기본 0.1보다 낮춤 — 과적합 방지)                           |
| **depth** (트리 깊이)    | **6**                                                                |
| eval_metric              | TotalF1 (Macro F1 최적화)                                            |
| 부스팅 방식              | Ordered Boosting (순서형, 데이터 누수 방지)                          |
| 손실 함수                | MultiClass (CatBoost 내부 Logloss)                                   |
| random_seed              | 42                                                                   |

**하이퍼파라미터 선택 근거 (표 아래 서술):**

```
Grid Search를 별도로 수행하지 않았다.
이유: 증강 후에도 N=1,000 수준이라 Grid Search 연산 오버헤드 대비 성능
개선폭이 미미하기 때문이다. CatBoost 공식 권고값(depth=6)을 기준으로
learning_rate만 0.1→0.05로 낮췄다. CV std가 6개 모델 중 최소여서
이미 충분히 안정적이었다.
```

---

### [표 4] 성능 비교 (TABLE 3 — 3행×5열)

원본 양식: 모델명 / Accuracy / Precision / Recall / F1 Score. **행 추가 가능하면 3개 작성.**

아래는 **1,000개 데이터 / 85차원 피처 / Stratified 10-Fold CV 기준**이다.
(Precision·Recall 정확값: 노트북 `classification_report` 출력에서 확인)

| 모델               | CV Accuracy | Precision (Macro) | Recall (Macro) | CV F1 (Macro) |
| ------------------ | ----------- | ----------------- | -------------- | ------------- |
| **CatBoost** ★최종 | **0.9570**  | 노트북 확인       | 노트북 확인    | **0.9567**    |
| GradientBoosting   | 노트북 확인 | 노트북 확인       | 노트북 확인    | 노트북 확인   |
| RandomForest       | 노트북 확인 | 노트북 확인       | 노트북 확인    | 노트북 확인   |

**도메인별 CV F1 (CatBoost 최종 모델):**

| 도메인         | F1 Score                                                     |
| -------------- | ------------------------------------------------------------ |
| **건축(arch)** | **0.9802** — 최고 (AIA A- 접두어 + 실명·층고 TEXT 신호 강함) |
| **전기(elec)** | 0.9662 — 전압·전선 규격 TEXT(220V, 2.5SQ 등) 핵심 구별 신호  |
| **소방(fire)** | 0.9505 — 배관과 ARC·CIRCLE 구조 공유로 상대적으로 어려움     |
| **배관(pipe)** | 0.9300 — 최저 (소방과 기하 패턴 유사, 관경 TEXT로 보완)      |

> 표 **아래**에 **IMG-08** 삽입 → 6개 모델 CV 박스플롯 (fold 간 분산 시각화)
> 표 **아래**에 **IMG-04** 삽입 → CatBoost 혼동 행렬 (소방↔배관 오분류 패턴)

**모델 선정 근거 (표 아래 서술):**

```
[중요] 데이터 증강 + 피처 강화 후 전체 모델 성능이 크게 향상됐다.
특히 CatBoost가 CV Macro F1 0.9567로 6개 모델 중 압도적 1위를 기록했다.

이전 74차원(435개) 실험에서는 RandomForest가 CV 1위였으나 CatBoost가
테스트셋에서 역전했다. 최종(85차원/1,000개) 실험에서는 CatBoost가
CV·테스트셋 모두에서 명확히 1위로 수렴했다.

모델 선정 기준: CV Macro F1 + 도메인별 F1 균형 + CV std 최소
→ CatBoost 선정
```

---

### [표 5] 학습 기법 (TABLE 4 — 5행×3열)

원본 양식: 기법명 / 설명 / 적용 여부(O/X).

| 기법                     | 설명                                                                      | 적용  |
| ------------------------ | ------------------------------------------------------------------------- | :---: |
| **데이터 증강**          | 실제 도면 435개 → 1,000개 (레이어명 변환·엔티티 샘플링 등 구조 보존 증강) | **O** |
| **SimpleImputer**        | bbox=inf→NaN 피처를 0으로 대체 (strategy='constant')                      | **O** |
| **StandardScaler**       | 0~1 비율 피처와 log1p 피처의 스케일 통일                                  | **O** |
| **Stratified Split**     | 불균형 클래스에서 train/test 비율 유지                                    | **O** |
| **Stratified K-Fold CV** | 훈련셋 안에서 하이퍼파라미터 비교 및 분산 추정                            | **O** |
| **Ordered Boosting**     | CatBoost 내장 — 소규모 데이터 target leakage 방지                         | **O** |

> 표 **아래**에 **IMG-05** 삽입 → CatBoost 피처 중요도 Top 20

**SimpleImputer 도입 트러블슈팅 (표 아래 서술):**

```
[트러블슈팅] GradientBoosting에서만 NaN 오류 발생

같은 데이터로 RandomForest는 정상 완료, GradientBoosting만 오류:
  ValueError: Input X contains NaN.

원인 체인:
  1) AutoCAD XLINE 엔티티의 bbox={x1:inf, y1:inf, x2:inf, y2:inf}
  2) abs(inf - inf) = NaN → avg_entity_area_log 피처 = NaN
  3) 특정 fold에서 zero-variance 피처가 StandardScaler에서 0/0=NaN 추가 발생
  4) GradientBoosting은 NaN 엄격 거부, RandomForest는 관대해서 통과

해결: 모든 Pipeline 첫 단계에 SimpleImputer(strategy='constant', fill_value=0) 추가
결과: 6개 모델 전체 정상 완료
```

---

## 서류 B: 학습된 인공지능 모델

---

### [표 1] 모델 구조도 (TABLE 0 — 4행×3열)

원본 양식: 계층 / 구성요소 / 설명 형식.

| 계층                   | 구성 요소                          | 상세 설명                                                                              |
| ---------------------- | ---------------------------------- | -------------------------------------------------------------------------------------- |
| **입력**               | CAD JSON                           | drawing_name / drawing_unit / layers[] / entities[]                                    |
| **Feature Extraction** | `extract_features()` → 85차원 벡터 | [A~P] 구조적+의미론적 피처(74차원) + [U]SOLID·해치(2차원) + [Q-T]소방·배관 강화(9차원) |
| **Preprocessing**      | `SimpleImputer + StandardScaler`   | NaN→0 대체 → Z-score 정규화                                                            |
| **Classification**     | `CatBoostClassifier`               | iterations=300, depth=6, lr=0.05 → 4클래스 확률                                        |

> 표 **위**에 **IMG-10** 삽입 → 파이프라인 전체 구조도 (85차원)

**파이프라인 구조 (텍스트 버전, 이미지 없을 때 대체):**

```
CAD JSON
  │
  ▼  extract_features()
85차원 numpy 벡터
  │
  ▼  SimpleImputer (fill_value=0)
NaN 제거 완료
  │
  ▼  StandardScaler
Z-score 정규화
  │
  ▼  CatBoostClassifier (iterations=300, depth=6, lr=0.05)
  │
  ▼
{"arch": 0.05, "elec": 0.82, "fire": 0.08, "pipe": 0.05}
  │  argmax
  ▼
"elec"  ← 도메인 문자열 반환
```

---

### [표 2] 성능 지표 (TABLE 1 — 5행×2열)

원본 양식: Accuracy / Precision / Recall / F1 Score.

**기준: 1,000개 데이터 / 85차원 / Stratified 10-Fold CV**

| 지표                  | 값                                       |
| --------------------- | ---------------------------------------- |
| **CV Accuracy**       | **95.70%**                               |
| **Precision** (Macro) | 노트북 `classification_report` 출력 확인 |
| **Recall** (Macro)    | 노트북 `classification_report` 출력 확인 |
| **CV F1 (Macro)**     | **95.67%**                               |

**추가 지표 (행 추가 추천):**

| 지표                  | 값                |
| --------------------- | ----------------- |
| ROC-AUC (OvR 평균)    | **0.9956**        |
| CV Macro F1 (10-Fold) | 0.9567 (CatBoost) |

**도메인별 F1 상세:**

| 도메인 | CV F1  | 특이사항                                                                     |
| ------ | ------ | ---------------------------------------------------------------------------- |
| arch   | 0.9802 | 가장 높음 — AIA A- 접두어 + 실명·층고 TEXT 강한 신호                         |
| elec   | 0.9662 | 높음 — 220V, 2.5SQ 등 전기 규격 TEXT                                         |
| fire   | 0.9505 | 중간 — 배관과 ARC·CIRCLE 구조 공유, 전용 TEXT 없는 단순 평면도는 구별 어려움 |
| pipe   | 0.9300 | 상대적 최저 — 소방과 기하 패턴 유사, 관경 TEXT로 보완                        |

> 표 **오른쪽/아래**에 **IMG-06** 삽입 → ROC 커브 (Macro AUC=0.9956 표시)
> 표 **아래**에 **IMG-07** 삽입 → 도메인별 F1 (arch 최고, pipe 최저 + 원인)
> 표 **아래**에 **IMG-09** 삽입 → 74차원(0.8074) vs 85차원(0.9567) 개선 비교

**도메인별 성능 해설 (표 아래 서술):**

```
도메인별 F1 (CV 기준, 최종 CatBoost, 85차원/1,000개):

  건축(arch): 최고(0.9802) — AIA 표준 레이어 접두어 A-WALL, A-DOOR가
              분류 신호가 강하고 실명·층고 TEXT도 배타적이다.
  전기(elec): 0.9662 — 전압(220V, 380V), 전선 규격(2.5SQ, 4SQ) TEXT가
              다른 도메인에서 거의 나타나지 않아 명확히 구별 가능.
  소방(fire): 0.9505 — 배관과 ARC·CIRCLE 구조를 공유한다. 스프링클러
              전용 TEXT(K-factor, lpm)가 없는 단순 평면도는 여전히 어렵다.
  배관(pipe): 최저(0.9300) — 소방과 기하 패턴이 가장 유사하다. 관경
              (50A, 100A) TEXT와 배관 재질(PVC, CPVC) 키워드로 보완했다.

ROC-AUC 0.9956의 의미:
  거의 완벽한 확률 보정. 틀릴 때도 2순위에 정답이 오는 경우가 대부분이다.
  predict_proba() 기반 DOMAIN_MISMATCH 경고 UI와 연동하면 실질 정확도 보완 가능.
```

---

### [표 3] 모델 저장 및 로드 (TABLE 2 — 5행×2열)

원본 양식: 파일명 / 저장 코드 / 로드 코드.

| 항목                | 내용                                                               |
| ------------------- | ------------------------------------------------------------------ |
| **모델 파일 (pkl)** | `backend/api/classifier_models/domain_classifier.pkl`              |
| **레이블 인코더**   | `backend/api/classifier_models/label_encoder.pkl`                  |
| **메타 JSON**       | `backend/api/classifier_models/domain_classifier_meta.json`        |
| **저장 코드**       | `joblib.dump(final_pipeline, model_dir / "domain_classifier.pkl")` |
| **로드 코드**       | `model = joblib.load(model_dir / "domain_classifier.pkl")`         |

**저장 전체 코드:**

```python
import joblib, json
from pathlib import Path

model_dir = Path("backend/api/classifier_models")
model_dir.mkdir(parents=True, exist_ok=True)

joblib.dump(final_pipeline, model_dir / "domain_classifier.pkl")
joblib.dump(le,             model_dir / "label_encoder.pkl")
with open(model_dir / "domain_classifier_meta.json", "w", encoding="utf-8") as f:
    json.dump(meta, f, ensure_ascii=False, indent=2)
```

**서비스 로드 코드 (`classifier.py`):**

```python
import joblib
from backend.services.agents.common.domain_classifier.feature_extractor import extract_features

model   = joblib.load("backend/api/classifier_models/domain_classifier.pkl")
encoder = joblib.load("backend/api/classifier_models/label_encoder.pkl")

feat   = extract_features(cad_json).reshape(1, -1)
domain = encoder.inverse_transform(model.predict(feat))[0]
# → "arch" | "elec" | "fire" | "pipe"
```

---

## 서류 작성 순서 및 이미지 삽입 위치 요약

```
서류 A (학습 결과서)
├── [표1] 비교 모델
│   └── 아래: IMG-03 (6개 모델 CV vs 테스트셋 비교)
├── [표2] 모델 구조
│   ├── 위:   IMG-10 (파이프라인 구조도, 85차원)
│   └── 아래: IMG-02 (피처 차원 타임라인 38→58→74→85)
├── [표3] 하이퍼파라미터
│   └── (이미지 없음, 텍스트 설명만)
├── [표4] 성능 비교
│   ├── 아래: IMG-08 (6개 모델 CV 박스플롯)
│   └── 아래: IMG-04 (CatBoost 혼동 행렬)
└── [표5] 학습 기법
    └── 아래: IMG-05 (CatBoost 피처 중요도 Top 20)

서류 B (학습된 모델)
├── [표1] 모델 구조도
│   └── 위: IMG-10 (파이프라인 구조도, 서류 A와 동일)
├── [표2] 성능 지표
│   ├── 옆/아래: IMG-06 (ROC 커브, AUC=0.9956)
│   ├── 아래:    IMG-07 (도메인별 F1 — arch 최고, pipe 최저)
│   └── 아래:    IMG-09 (74차원 vs 85차원 비교)
└── [표3] 저장 및 로드
    └── (이미지 없음, 코드블록만)

IMG-01 (EDA) → 서류 A 표2 앞 또는 별도 첨부 페이지 추천
```

---

## 트러블슈팅 요약표 (서류 A·B 어디든 삽입 가능)

| 발생 시점 | 문제                                           | 원인                        | 해결                                          |
| --------- | ---------------------------------------------- | --------------------------- | --------------------------------------------- |
| 1차 학습  | CV 99% → 실제 0.6 급락                         | 합성 데이터 leakage         | 합성 폐기, 키워드 제거 후 실제 435개로 재설계 |
| 피처 추출 | `avg_entity_area_log = NaN` (18%)              | XLINE bbox=inf              | `np.isfinite()` 필터 추가                     |
| 피처 추출 | 한글 키워드 미매칭                             | macOS NFD vs Windows NFC    | `unicodedata.normalize("NFC")` 추가           |
| 피처 추출 | unit 원핫 전부 0 (19%)                         | INSUNITS=None 미처리        | `unit_map.get(raw, "unknown")` 처리           |
| 학습      | GradientBoosting `ValueError: NaN`             | SimpleImputer 없음          | 모든 Pipeline에 Imputer 추가                  |
| 학습      | CatBoost `AttributeError: __sklearn_tags__`    | sklearn 1.8.0 호환 오류     | catboost 1.2.8 → 1.2.10 업그레이드            |
| 학습      | `re.error: missing )`                          | 정규식 괄호 누락 + ² 인코딩 | 괄호 추가, `\u00b2` 이스케이프                |
| 메타 저장 | `"keyword_features": false`                    | 38차원 코드 잔재            | `True`로 수정                                 |
| 피처명    | 이름 8개 불일치 (`has_...` vs `txt_..._ratio`) | 설계 변경 후 미갱신         | 함수 내 이름 목록 일괄 수정                   |
| 데이터    | 435개 부족으로 소방·배관 F1 불안정             | 클래스별 샘플 편중          | 구조 보존 증강 → 1,000개, 전체 F1 0.95+ 달성  |

---

## 성능 개선 타임라인 (이미지 없을 때 텍스트 대체)

```
단계                         데이터          피처     CV/Test Macro F1
────────────────────────────────────────────────────────────────────────
[×] 합성+실제 혼합           2,224개         74차원   ~~99%~~ (무효: leakage)
[1] 구조적 통계만            224개           38차원   0.71  (단일 출처 편향)
[2] 다출처 추가              435개           38차원   0.67  (다양화로 하락)
[3] AIA 접두어 추가          435개           58차원   0.74
[4] 키워드+TEXT 추가         435개           74차원   0.8074 ← 목표 0.80 돌파
[★] SOLID 추가+증강          1,000개         85차원   0.9567 ← 최종 (CV F1)
```

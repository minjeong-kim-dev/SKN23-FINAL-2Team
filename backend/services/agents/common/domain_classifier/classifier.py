"""
File    : backend/services/agents/common/domain_classifier/classifier.py
Author  : 김다빈
Create  : 2026-04-21

Description :
    학습된 RandomForest 도메인 분류기 래퍼.
    CAD JSON 딕셔너리를 받아 도메인 문자열(arch/elec/fire/pipe)을 반환함.

    사용처: backend/services/agent_service.py
        → domain="auto" 처리 시 DomainClassifier.predict() 호출

    모델 경로: backend/api/classifier_models/domain_classifier.pkl
               backend/api/classifier_models/label_encoder.pkl
               backend/api/classifier_models/domain_classifier_meta.json

Modification History :
    2026-04-21 | 김다빈 | 최초 작성
"""

import json
import logging
from pathlib import Path

import numpy as np

from backend.services.agents.common.domain_classifier.feature_extractor import extract_features

logger = logging.getLogger(__name__)

# 모델 파일 기본 경로 (프로젝트 루트 기준)
_PROJECT_ROOT = Path(__file__).resolve().parents[5]
_MODEL_DIR    = _PROJECT_ROOT / "backend" / "api" / "classifier_models"

# 도메인 코드 → 도메인 문자열 매핑
DOMAIN_LABELS = ["arch", "elec", "fire", "pipe"]


class DomainClassifier:
    """
    CAD JSON → 도메인 분류기.

    Parameters
    ----------
    model_dir : str | Path | None
        모델 파일 디렉토리. None이면 기본 경로(_MODEL_DIR) 사용.

    Examples
    --------
    >>> from backend.services.agents.common.domain_classifier.classifier import DomainClassifier
    >>> clf = DomainClassifier()
    >>> domain = clf.predict(cad_json)  # "arch" | "elec" | "fire" | "pipe"
    """

    def __init__(self, model_dir: str | Path | None = None) -> None:
        self._model_dir = Path(model_dir) if model_dir else _MODEL_DIR
        self._model     = None
        self._encoder   = None
        self._meta: dict = {}
        self._loaded = False

        # 초기화 시 즉시 로드
        self._load()

    # ──────────────────────────────────────────────────────────────────────
    # Private
    # ──────────────────────────────────────────────────────────────────────

    def _load(self) -> None:
        """모델, 레이블 인코더, 메타 JSON 로드"""
        try:
            import joblib  # 런타임에 import (의존성 최소화)
        except ImportError:
            logger.error("joblib 없음 — pip install joblib 필요")
            return

        model_path   = self._model_dir / "domain_classifier.pkl"
        encoder_path = self._model_dir / "label_encoder.pkl"
        meta_path    = self._model_dir / "domain_classifier_meta.json"

        if not model_path.exists():
            logger.error(f"모델 파일 없음: {model_path}")
            return
        if not encoder_path.exists():
            logger.error(f"레이블 인코더 없음: {encoder_path}")
            return

        self._model   = joblib.load(model_path)
        self._encoder = joblib.load(encoder_path)

        if meta_path.exists():
            with open(meta_path, encoding="utf-8") as f:
                self._meta = json.load(f)

        self._loaded = True
        logger.info(
            f"도메인 분류기 로드 완료 — "
            f"모델={self._meta.get('model_name', 'unknown')}, "
            f"클래스={self._meta.get('classes', [])}"
        )

    # ──────────────────────────────────────────────────────────────────────
    # Public
    # ──────────────────────────────────────────────────────────────────────

    @property
    def is_loaded(self) -> bool:
        """모델 로드 성공 여부"""
        return self._loaded

    @property
    def meta(self) -> dict:
        """모델 메타 정보"""
        return self._meta

    def predict(self, cad_json: dict) -> str:
        """
        CAD JSON 딕셔너리를 입력받아 도메인 문자열 반환.

        Parameters
        ----------
        cad_json : dict
            drawing_name, drawing_unit, layers[], entities[] 포함

        Returns
        -------
        str
            "arch" | "elec" | "fire" | "pipe"
            모델 미로드 시 "arch" 폴백 반환

        Raises
        ------
        ValueError
            cad_json이 dict가 아닐 때
        """
        if not isinstance(cad_json, dict):
            raise ValueError(f"cad_json은 dict여야 함, 받은 타입: {type(cad_json)}")

        if not self._loaded:
            logger.warning("분류기 미로드 — 폴백 도메인 'arch' 반환")
            return "arch"

        # 피처 벡터 추출
        feat = extract_features(cad_json).reshape(1, -1)

        # 예측
        try:
            pred_encoded = self._model.predict(feat)
            domain = self._encoder.inverse_transform(pred_encoded)[0]
            return str(domain)
        except Exception as e:
            logger.error(f"분류 오류: {e} — 폴백 'arch' 반환")
            return "arch"

    def predict_proba(self, cad_json: dict) -> dict[str, float]:
        """
        도메인별 확률값 반환.

        Parameters
        ----------
        cad_json : dict
            CAD JSON 딕셔너리

        Returns
        -------
        dict[str, float]
            {"arch": 0.9, "elec": 0.05, "fire": 0.03, "pipe": 0.02} 형태
        """
        if not self._loaded:
            logger.warning("분류기 미로드 — 균등 확률 반환")
            return {d: 0.25 for d in DOMAIN_LABELS}

        feat = extract_features(cad_json).reshape(1, -1)

        try:
            proba = self._model.predict_proba(feat)[0]
            classes = self._encoder.classes_
            return {str(cls): float(p) for cls, p in zip(classes, proba)}
        except Exception as e:
            logger.error(f"확률 추론 오류: {e}")
            return {d: 0.25 for d in DOMAIN_LABELS}

    def predict_batch(self, cad_json_list: list[dict]) -> list[str]:
        """
        여러 CAD JSON을 한번에 분류.

        Parameters
        ----------
        cad_json_list : list[dict]
            CAD JSON 딕셔너리 리스트

        Returns
        -------
        list[str]
            도메인 문자열 리스트 (순서 유지)
        """
        if not self._loaded:
            logger.warning("분류기 미로드 — 폴백 'arch' 반환")
            return ["arch"] * len(cad_json_list)

        if not cad_json_list:
            return []

        feats = np.stack([extract_features(j) for j in cad_json_list])

        try:
            pred_encoded = self._model.predict(feats)
            return [str(d) for d in self._encoder.inverse_transform(pred_encoded)]
        except Exception as e:
            logger.error(f"배치 분류 오류: {e}")
            return ["arch"] * len(cad_json_list)

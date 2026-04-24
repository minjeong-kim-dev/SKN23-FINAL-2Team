"""
File    : backend/services/payload_service.py
Author  : 양창일
Create  : 2026-04-13
Description : agent 요청 payload를 state 저장용 표준 구조로 정규화하는 서비스

Modification History :
    - 2026-04-13 (양창일) : drawing_data 및 retrieved_laws 정규화 함수 추가
"""

from collections import Counter
from typing import Any

# C#에서 전체 + 선택 구간 동시 전송 시 cad_interop가 drawing_data에 설정
CONTEXT_MODE_FULL = "full"
CONTEXT_MODE_FULL_WITH_FOCUS = "full_with_focus"


def should_preserve_full_entities(drawing_data: dict[str, Any]) -> bool:
    """전체 맥락 유지(선택으로 entities 축소하지 않음)."""
    return drawing_data.get("context_mode") == CONTEXT_MODE_FULL_WITH_FOCUS


def normalize_agent_payload(payload: dict[str, Any]) -> dict[str, Any]:
    normalized_payload = dict(payload)
    normalized_payload["drawing_data"] = normalize_drawing_data(payload)
    normalized_payload["retrieved_laws"] = normalize_retrieved_laws(payload)
    normalized_payload["active_object_ids"] = normalize_active_object_ids(payload)
    return normalized_payload


def recompute_layer_entity_counts(cad_data: dict[str, Any]) -> None:
    """
    C#에서 청크로 쪼개 전송한 뒤 엔티티를 합친 경우, layers[].entity_count 를 entities 기준으로 다시 맞춘다.
    """
    if not isinstance(cad_data, dict):
        return
    entities = cad_data.get("entities") or []
    c = Counter()
    for e in entities:
        if not isinstance(e, dict):
            continue
        layer = e.get("layer")
        c[str(layer) if layer is not None else ""] += 1
    for layer in cad_data.get("layers") or []:
        if not isinstance(layer, dict):
            continue
        name = layer.get("name")
        if name is not None:
            layer["entity_count"] = c.get(str(name), 0)


def normalize_drawing_data(payload: dict[str, Any]) -> dict[str, Any]:
    """
    C# `cad_data` / `drawing_data` 정규화. 배관 검토는 별도로
    `arch_pipe_layer_split.build_piping_review_layout` → piping_split_v1( layer_roles, spatial_hints 등 )를
    `raw_layout_data`에 실어 쓰며, 엔티티 단위 `layer_role`는 그 결과에 병합됨.
    """
    drawing_data = payload.get("drawing_data")
    if isinstance(drawing_data, dict):
        return drawing_data

    cad_data = payload.get("cad_data")
    if isinstance(cad_data, dict):
        entities = cad_data.get("entities", [])
        layers = cad_data.get("layers", [])
        metadata = cad_data.get("metadata", {})
        return {
            "project_name":  metadata.get("project_name", ""),
            "floor":         metadata.get("floor", ""),
            "space_name":    metadata.get("space_name", ""),
            "usage":         metadata.get("usage", ""),
            "drawing_unit":  cad_data.get("drawing_unit", "unknown"),
            "entity_count":  len(entities),
            "layer_count":   len(layers),
            "layers":        layers,
            "entities":      entities,          # 전체 엔티티 목록 (ArchParserAgent 등 사용)
            "objects":       entities[:50],     # 프론트엔드 미리보기용 (하위 호환)
        }

    return {}


def normalize_retrieved_laws(payload: dict[str, Any]) -> list[dict[str, Any]]:
    retrieved_laws = payload.get("retrieved_laws")
    if not isinstance(retrieved_laws, list):
        return []

    normalized_laws: list[dict[str, Any]] = []
    for index, law in enumerate(retrieved_laws):
        if not isinstance(law, dict):
            continue

        normalized_laws.append(
            {
                "chunk_id": str(law.get("chunk_id", f"temp_chunk_{index}")),
                "document_id": str(law.get("document_id", law.get("doc_id", ""))),
                "legal_reference": str(law.get("legal_reference", law.get("reference", ""))),
                "snippet": str(law.get("snippet", law.get("content", ""))),
                "score": float(law.get("score", 0.0) or 0.0),
                "source_type": str(law.get("source_type", "master")),
            }
        )

    return normalized_laws


def normalize_active_object_ids(payload: dict[str, Any]) -> list[str]:
    active_object_ids = payload.get("active_object_ids")
    if not isinstance(active_object_ids, list):
        return []
    return [str(object_id) for object_id in active_object_ids]

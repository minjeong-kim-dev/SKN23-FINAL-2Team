"""
scripts/download_models.py
---------------------------
BGE-M3 임베딩 모델과 Qwen3-Reranker-0.6B 를 HuggingFace 표준 캐시 구조로
로컬에 다운로드합니다.

사용법:
  # 기본 위치(./models)에 저장
  python scripts/download_models.py

  # 위치 지정
  MODEL_DIR=/data/models python scripts/download_models.py

Docker 배포 시:
  1. 이 스크립트를 EC2 호스트에서 한 번 실행
  2. docker-compose.yml의 model_cache 볼륨이 ./models 를 마운트
  3. 백엔드 컨테이너 내 HF_HOME=/app/models 이므로 오프라인으로 바로 사용 가능
"""

import os
import sys

MODEL_DIR = os.environ.get("MODEL_DIR", os.path.join(os.path.dirname(__file__), "..", "models"))
MODEL_DIR = os.path.abspath(MODEL_DIR)

MODELS = [
    {
        "repo_id": "BAAI/bge-m3",
        "desc": "BGE-M3 다국어 임베딩 모델 (Dense 1024차원)",
    },
    {
        "repo_id": "Qwen/Qwen3-Reranker-0.6B",
        "desc": "Qwen3 생성형 리랭커 (Yes/No 스코어링, 0.6B)",
    },
]


def download_all(token: str | None = None) -> None:
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        print("[ERROR] huggingface_hub 미설치. 먼저 실행하세요:")
        print("  pip install huggingface_hub")
        sys.exit(1)

    os.makedirs(MODEL_DIR, exist_ok=True)
    print(f"[Models] 다운로드 대상 디렉터리: {MODEL_DIR}\n")

    for m in MODELS:
        repo_id = m["repo_id"]
        desc    = m["desc"]
        print(f">> {repo_id}  ({desc})")
        # Windows 등에서 캐시 symlink 실패(OSError 1314) 방지: local_dir에 직접 펼침
        dest = os.path.join(MODEL_DIR, repo_id.replace("/", "__"))
        try:
            local_path = snapshot_download(
                repo_id=repo_id,
                local_dir=dest,
                local_files_only=False,
                token=token,
                ignore_patterns=["*.msgpack", "flax_model*", "tf_model*", "rust_model*"],
            )
            print(f"  [OK] saved: {local_path}\n")
        except Exception as e:
            print(f"  [FAIL] {e}\n")
            raise


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="AI 모델 로컬 다운로드")
    parser.add_argument("--token", default=None, help="HuggingFace 액세스 토큰 (비공개 모델용)")
    args = parser.parse_args()

    download_all(token=args.token)
    print("[DONE] All models downloaded.")
    print(f"   MODEL_DIR={MODEL_DIR}")
    print("   docker-compose.yml의 model_cache 볼륨이 이 디렉터리를 가리키도록 설정하세요.")

"""
File    : scripts/deploy_plugin.py
Create  : 2026-04-28
Description : 빌드된 플러그인 ZIP을 S3에 업로드하고 latest.json 메타데이터를 갱신.

Usage:
    python scripts/deploy_plugin.py --version 1.0.0 --zip build_output/CadSllmAgent_v1.0.0.zip
    python scripts/deploy_plugin.py --version 1.1.0 --zip build_output/CadSllmAgent_v1.1.0.zip --notes "버그 수정"
"""

import argparse
import json
import os
import sys
import io
import hashlib

# Windows cp949 stdout 깨짐 방지
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

# 프로젝트 루트를 sys.path에 추가 (backend 패키지 import 가능)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv
load_dotenv(os.path.join(ROOT, ".env"))

import boto3
from botocore.exceptions import ClientError


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main():
    parser = argparse.ArgumentParser(description="CadSllmAgent S3 deploy")
    parser.add_argument("--version", required=True, help="version (e.g. 1.0.0)")
    parser.add_argument("--zip", required=True, help="ZIP file path")
    parser.add_argument("--installer", default=None, help="Installer EXE file path")
    parser.add_argument("--notes", default="", help="release notes")
    parser.add_argument("--bucket", default=None, help="S3 bucket name")
    args = parser.parse_args()

    bucket = args.bucket or os.environ.get("AWS_S3_BUCKET_NAME", "skn23-final-2team")
    region = os.environ.get("AWS_REGION", "ap-northeast-2")
    zip_path = os.path.abspath(args.zip)
    installer_path = os.path.abspath(args.installer) if args.installer else None

    if not os.path.isfile(zip_path):
        print(f"[ERROR] ZIP not found: {zip_path}")
        sys.exit(1)
    if installer_path and not os.path.isfile(installer_path):
        print(f"[ERROR] Installer not found: {installer_path}")
        sys.exit(1)

    file_size = os.path.getsize(zip_path)
    installer_size = os.path.getsize(installer_path) if installer_path else None
    zip_sha256 = sha256_file(zip_path)
    installer_sha256 = sha256_file(installer_path) if installer_path else None
    zip_key = f"plugin/CadSllmAgent_v{args.version}.zip"
    installer_key = f"plugin/CadSllmAgent.Installer_v{args.version}.exe" if installer_path else None
    meta_key = "plugin/latest.json"

    print()
    print("=" * 50)
    print(f"  CadSllmAgent S3 Deploy - v{args.version}")
    print("=" * 50)
    print(f"  Bucket:   s3://{bucket}")
    print(f"  ZIP Key:       {zip_key}")
    print(f"  ZIP Size:      {file_size / 1024 / 1024:.2f} MB")
    if installer_path:
        print(f"  Installer Key: {installer_key}")
        print(f"  Installer:     {installer_size / 1024 / 1024:.2f} MB")
    print()

    s3 = boto3.client(
        "s3",
        aws_access_key_id=os.environ.get("AWS_ACCESS_KEY_ID"),
        aws_secret_access_key=os.environ.get("AWS_SECRET_ACCESS_KEY"),
        region_name=region,
    )

    # 1. ZIP upload
    print("[1/2] ZIP upload... ", end="", flush=True)
    try:
        s3.upload_file(
            zip_path,
            bucket,
            zip_key,
            ExtraArgs={"ServerSideEncryption": "AES256", "ContentType": "application/zip"},
        )
        print("OK")
    except ClientError as e:
        print(f"FAIL\n  Error: {e}")
        sys.exit(1)

    if installer_path:
        print("[1b/2] Installer upload... ", end="", flush=True)
        try:
            s3.upload_file(
                installer_path,
                bucket,
                installer_key,
                ExtraArgs={"ServerSideEncryption": "AES256", "ContentType": "application/vnd.microsoft.portable-executable"},
            )
            print("OK")
        except ClientError as e:
            print(f"FAIL\n  Error: {e}")
            sys.exit(1)
    # 2. latest.json update
    print("[2/2] latest.json update... ", end="", flush=True)
    meta = {
        "latest_version": args.version,
        "zip_key": zip_key,
        "release_notes": args.notes,
        "file_size": file_size,
        "sha256": zip_sha256,
    }
    if installer_path:
        meta.update({
            "installer_key": installer_key,
            "installer_file_size": installer_size,
            "installer_sha256": installer_sha256,
        })
    try:
        s3.put_object(
            Bucket=bucket,
            Key=meta_key,
            Body=json.dumps(meta, ensure_ascii=False).encode("utf-8"),
            ContentType="application/json",
            ServerSideEncryption="AES256",
        )
        print("OK")
    except ClientError as e:
        print(f"FAIL\n  Error: {e}")
        sys.exit(1)

    print()
    print("=" * 50)
    print(f"  v{args.version} deploy complete!")
    print(f"  ZIP:       s3://{bucket}/{zip_key}")
    if installer_key:
        print(f"  Installer: s3://{bucket}/{installer_key}")
    print(f"  Meta: s3://{bucket}/{meta_key}")
    print("=" * 50)
    print()


if __name__ == "__main__":
    main()

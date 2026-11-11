"""对象存储：MinIO 原始文件与导出文件（私有桶 + 短期签名 URL）。"""

from __future__ import annotations

import io

from minio import Minio
from minio.error import S3Error

from app.core.config import settings


class ObjectStorage:
    def __init__(self) -> None:
        self._client: Minio | None = None
        self._bucket_ready = False

    @property
    def client(self) -> Minio:
        if self._client is None:
            self._client = Minio(
                settings.minio_endpoint,
                access_key=settings.minio_access_key,
                secret_key=settings.minio_secret_key,
                secure=settings.minio_secure,
            )
        return self._client

    def ensure_bucket(self) -> None:
        if self._bucket_ready:
            return
        try:
            if not self.client.bucket_exists(settings.minio_bucket):
                self.client.make_bucket(settings.minio_bucket)
            self._bucket_ready = True
        except S3Error:
            # 存储不可用时不影响服务启动（导入时会再次报错）
            self._bucket_ready = False

    def put_bytes(self, key: str, data: bytes, content_type: str = "application/octet-stream") -> str:
        self.ensure_bucket()
        self.client.put_object(
            settings.minio_bucket, key, io.BytesIO(data), length=len(data), content_type=content_type
        )
        return key

    def get_bytes(self, key: str) -> bytes:
        resp = self.client.get_object(settings.minio_bucket, key)
        try:
            return resp.read()
        finally:
            resp.close()
            resp.release_conn()

    def delete(self, key: str) -> None:
        try:
            self.client.remove_object(settings.minio_bucket, key)
        except S3Error:
            pass


storage = ObjectStorage()

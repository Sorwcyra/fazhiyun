"""演示数据脚本：创建知识库 + 导入示例法规文本 + 走完整 RAG 入库链路。

用法（在 backend/ 目录下）：
    uv run python scripts/seed_demo.py

前置条件：MySQL / Redis / Qdrant / MinIO 容器已启动（docker compose up -d mysql redis qdrant minio）。
若向量服务不可用，可在 .env 中设置 EMBEDDING_PROVIDER=hash 以便联调。
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.config import settings  # noqa: E402
from app.core.db import Base, SessionLocal, engine  # noqa: E402
from app.models import Document, KnowledgeBase, User  # noqa: E402
from app.services.pipeline import process_document  # noqa: E402
from app.services.storage import storage  # noqa: E402
from app.utils import new_id  # noqa: E402
from app.utils.enums import DocumentStatus, Role, SourceType  # noqa: E402

SAMPLE = """# 中华人民共和国民法典（节选）

## 第一编 总则

### 第一章 基本规定

第一条 为了保护民事主体的合法权益，调整民事关系，维护社会和经济秩序，适应中国特色社会主义发展要求，弘扬社会主义核心价值观，根据宪法，制定本法。

第二条 民法调整平等主体的自然人、法人和非法人组织之间的人身关系和财产关系。

第三条 民事主体的人身权利、财产权利以及其他合法权益受法律保护，任何组织或者个人不得侵犯。

### 第二章 自然人

第十三条 自然人从出生时起到死亡时止，具有民事权利能力，依法享有民事权利，承担民事义务。

第十七条 十八周岁以上的自然人为成年人。不满十八周岁的自然人为未成年人。

第十八条 成年人为完全民事行为能力人，可以独立实施民事法律行为。

### 第九章 诉讼时效

第一百八十八条 向人民法院请求保护民事权利的诉讼时效期间为三年。法律另有规定的，依照其规定。

诉讼时效期间自权利人知道或者应当知道权利受到损害以及义务人之日起计算。法律另有规定的，依照其规定。但是，自权利受到损害之日起超过二十年的，人民法院不予保护，有特殊情况的，人民法院可以根据权利人的申请决定延长。

第一百九十二条 诉讼时效期间届满的，义务人可以提出不履行义务的抗辩。

诉讼时效期间届满后，义务人同意履行的，不得以诉讼时效期间届满为由抗辩；义务人已经自愿履行的，不得请求返还。

## 第二编 物权

第二百零七条 国家、集体、私人的物权和其他权利人的物权受法律平等保护，任何组织或者个人不得侵犯。
"""


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        admin = db.query(User).filter(User.username == settings.admin_username).one_or_none()
        if admin is None:
            from app.core.security import hash_password

            admin = User(
                id="usr_admin",
                username=settings.admin_username,
                display_name="系统管理员",
                password_hash=hash_password(settings.admin_password),
                role=Role.SYS_ADMIN,
            )
            db.add(admin)
            db.commit()
            print(f"已创建初始管理员：{settings.admin_username} / {settings.admin_password}")

        kb = KnowledgeBase(
            id=new_id("kb"),
            name="民法典示例知识库",
            description="演示用：民法典节选（总则 / 自然人 / 诉讼时效 / 物权）",
            owner_id=admin.id,
            visibility="shared",
        )
        db.add(kb)
        db.commit()
        print(f"已创建知识库：{kb.name}（{kb.id}）")

        doc_id = new_id("doc")
        key = f"kb/{kb.id}/doc/{doc_id}.md"
        storage.put_bytes(key, SAMPLE.encode("utf-8"), content_type="text/markdown")

        doc = Document(
            id=doc_id,
            kb_id=kb.id,
            source_type=SourceType.FILE,
            source_ref=key,
            title="中华人民共和国民法典（节选）",
            status=DocumentStatus.UPLOADED,
            created_by=admin.id,
        )
        db.add(doc)
        db.commit()

        print("开始处理：解析 → 切块 → 向量化 → 入库 …")
        process_document(db, doc.id)

        db.refresh(doc)
        print(f"处理完成：status={doc.status} quality={doc.quality} chunks={doc.chunk_count}")
        if doc.error:
            print(f"错误信息：{doc.error}")
        if doc.status == DocumentStatus.INDEXED:
            print("\n可在前端「智能问答」中选择该知识库提问，例如：")
            print("  · 向人民法院请求保护民事权利的诉讼时效期间是多长？")
            print("  · 民法典关于民事权利能力是如何规定的？")
    finally:
        db.close()


if __name__ == "__main__":
    main()

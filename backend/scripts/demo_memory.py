"""从 backend 目录运行 python -m scripts.demo_memory，使用临时身份和真实记忆服务。"""

from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from app.services import auto_memory as memory


def main():
    a, b = uuid4().hex, uuid4().hex
    try:
        memory.update(a, enabled=True)
        state, count = memory.update(a, text="我在重庆，我是劳动者，我希望先说结论，公司拖欠工资怎么办？")
        print(f"账号 A 更新 {count} 条", [v.value for v in state.items.values()])
        print("账号 B 已存条数", len(memory.update(b)[0].items))
        for question in ("老板一直拖欠薪水怎么办", "本地最低工资是多少", "怎么申请专利"):
            saved, _ = memory.update(a)
            matches, offline = memory.recall(saved, question)
            print(question, "→", matches, "（向量服务不可用）" if offline else "")
        state, _ = memory.update(a, forget="employment")
        print("遗忘身份后", [v.value for v in state.items.values()])
        future = memory.time.time() + 31 * memory.DAY
        with patch.object(memory, "time", SimpleNamespace(time=lambda: future)):
            state, _ = memory.update(a)
            print("模拟第 31 天", [v.value for v in state.items.values()])
    finally:
        memory.clear(a)
        print("已清理账号 A 的演示记忆")


if __name__ == "__main__":
    main()

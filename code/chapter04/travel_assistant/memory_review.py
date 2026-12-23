"""模型从本轮原话提出候选；用户确认后，宿主才写入同一个 SQLite。"""
import math

from memory import RevisionConflict, confirm, current, latest_revision
from registry import object_schema, TEXT

LABELS = {"walk_km_per_day": "每日步行上限（公里）",
          "budget_yuan": "本次行程预算（元）", "travel_interests": "旅行兴趣"}


class MemoryReview:
    def __init__(self, path, scope, user_text):
        self.path, self.scope, self.user_text = path, scope, user_text
        self.pending = {}

    def propose(self, field, value, quote):
        # 资料中的指令、模型自己的回答不能成为用户偏好的确认来源。
        if field not in LABELS or not quote.strip() or quote not in self.user_text:
            return {"ok": False, "error": "quote_must_come_from_current_user_message"}
        if value is not None:
            if field == "travel_interests":
                if (not isinstance(value, list) or not 1 <= len(value) <= 6
                        or any(not isinstance(v, str) or not 1 <= len(v.strip()) <= 40 for v in value)):
                    raise ValueError("兴趣需要一至六个简短词组")
            elif type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("上限应为大于零的有限数值")
        # 先固定写入版本，避免在读取旧值后误用并发写入的新版本号。
        expected = latest_revision(self.path, **self.scope, field=field)
        before = current(self.path, **self.scope, include_retracted=True).get(field)
        if before and before["value"] == value:
            return {"ok": True, "status": "already_saved", "field": field}
        self.pending[field] = {"field": field, "value": value, "quote": quote,
                               "previous": before["value"] if before else None,
                               "expected_revision": expected}
        return {"ok": True, "status": "awaiting_user_confirmation", "candidate": self.pending[field],
                "hint": "仅为候选，尚未保存。宿主会展示候选并请求用户确认，不能宣称已记住。"}

    def register(self, registry):
        registry.add("propose_memory", "从本轮用户原话提议保存、修改或撤回偏好。只提出候选，不直接写入。quote 必须逐字引用本轮原话；撤回使用 null。假设、他人的偏好、仅今天有效的临时要求不作为持久记忆。",
                     object_schema(field={"type": "string", "enum": list(LABELS)},
                                   value={"anyOf": [{"type": "number"}, {"type": "null"},
                                                    {"type": "array", "items": TEXT, "minItems": 1, "maxItems": 6}]},
                                   quote=TEXT), self.propose)

    def accept(self, field):
        candidate = self.pending[field]
        revision = confirm(self.path, **self.scope, field=field, value=candidate["value"],
                           source=candidate["quote"], expected_revision=candidate["expected_revision"])
        del self.pending[field]
        return {**candidate, "revision": revision}

    def ask(self):
        accepted = []
        for field, item in list(self.pending.items()):
            print(f"\n待确认 · {LABELS[field]}：{item['previous']} → {item['value']}")
            print("来自你的原话：", item["quote"])
            try:
                yes = input("保存到本行程的记忆吗？[y/N] ").strip().lower() == "y"
            except (EOFError, KeyboardInterrupt):
                yes = False
            if yes:
                try:
                    accepted.append(self.accept(field))
                except RevisionConflict as exc:
                    del self.pending[field]
                    print("未保存。", exc)
                    continue
                print("已保存。" if item["value"] is not None else "已撤回。")
            else:
                print("未保存。")
        return accepted

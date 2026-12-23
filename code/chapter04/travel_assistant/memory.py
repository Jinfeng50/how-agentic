"""保存用户明确确认的偏好；用范围和版本选择当前记录。"""
from contextlib import contextmanager
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3

from context import TaskState, ContextBuilder
from registry import object_schema


@contextmanager
def database(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        connection.execute("""CREATE TABLE IF NOT EXISTS preferences (
            user_id TEXT, task_id TEXT, field TEXT, revision INTEGER,
            value TEXT, source TEXT, recorded_at TEXT, valid_from TEXT, valid_until TEXT,
            PRIMARY KEY(user_id, task_id, field, revision))""")
        connection.commit()
        with connection:
            yield connection
    finally:
        connection.close()


def timestamp(value=None):
    instant = datetime.now(timezone.utc) if value is None else datetime.fromisoformat(value)
    if instant.tzinfo is None:
        raise ValueError("时间必须包含时区，例如 2026-12-01T09:00:00+08:00")
    return instant.astimezone(timezone.utc).isoformat()


def latest_revision(path, user_id, task_id, field):
    # 写入版本看全部记录，不使用某个有效时刻选中的历史版本。
    with database(path) as db:
        return db.execute("""SELECT COALESCE(MAX(revision), 0) FROM preferences
            WHERE user_id=? AND task_id=? AND field=?""", (user_id, task_id, field)).fetchone()[0]


def current(path, user_id, task_id, include_retracted=False, at=None):
    at = timestamp(at)
    with database(path) as db:
        rows = db.execute("""SELECT p.* FROM preferences p
            WHERE user_id=? AND task_id=? AND valid_from<=?
              AND (valid_until IS NULL OR ?<valid_until)
            ORDER BY field, valid_from DESC, revision DESC""", (user_id, task_id, at, at)).fetchall()
    selected = {}
    for row in rows:
        selected.setdefault(row["field"], {**dict(row), "value": json.loads(row["value"])})
    # 先选择版本再过滤撤回，不能让被撤回的旧值重新浮现。
    return {key: item for key, item in selected.items() if include_retracted or item["value"] is not None}


class RevisionConflict(ValueError):
    """确认前，同一字段已有其他写入。"""


def confirm(path, user_id, task_id, field, value, source, expected_revision,
            valid_from=None, valid_until=None):
    # 只有明确的用户入口调用；模型工具没有写权限。None 表示撤回。
    if not all(isinstance(x, str) and x.strip() for x in (user_id, task_id, field, source)):
        raise ValueError("用户、任务、字段和来源不能为空")
    serialized = json.dumps(value, ensure_ascii=False, allow_nan=False)
    recorded_at = timestamp()
    valid_from = timestamp(valid_from) if valid_from else recorded_at
    valid_until = timestamp(valid_until) if valid_until else None
    if valid_until is not None and valid_until <= valid_from:
        raise ValueError("有效区间的结束必须晚于开始")
    with database(path) as db:
        db.execute("BEGIN IMMEDIATE")
        revision = db.execute("""SELECT COALESCE(MAX(revision), 0) FROM preferences
            WHERE user_id=? AND task_id=? AND field=?""", (user_id, task_id, field)).fetchone()[0]
        if revision != expected_revision:
            raise RevisionConflict("偏好版本已变化，请回读后再确认")
        db.execute("INSERT INTO preferences VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   (user_id, task_id, field, revision + 1, serialized, source,
                    recorded_at, valid_from, valid_until))
    return revision + 1


def register_memory(registry, path, user_id, task_id, at=None):
    # 范围由宿主绑定，模型不能更换用户或行程。
    registry.add("read_memory", "读取本用户在当前行程中已确认、仍有效的偏好及其来源。",
                 object_schema(), lambda: {"ok": True, "records": current(path, user_id, task_id, at=at)})


def build_with_memory(builder, messages, tools, path, user_id, task_id, at=None):
    state = TaskState()
    records = current(path, user_id, task_id, include_retracted=True, at=at)
    for field, record in records.items():
        # 撤回也要进入当前状态，避免旧工具结果继续充当有效偏好。
        state.confirm(field, record["value"], record["source"])
        state.values[field]["origin"] = "saved_memory"
        state.values[field]["revision"] = record["revision"]
    # 本轮明确要求覆盖历史偏好，但不回写长期存储。
    state.values.update(builder.state.values)
    # 保存完整历史，但本次输入中的旧读取结果必须使用当前视图。
    view = copy.deepcopy(messages)
    calls = {}
    for message in view:
        for call in message.get("tool_calls") or []:
            calls[call["id"]] = call["function"]["name"]
        if message["role"] == "tool" and calls.get(message.get("tool_call_id")) == "read_memory":
            message["content"] = json.dumps({"ok": True, "records": records}, ensure_ascii=False)
    view_builder = ContextBuilder(state, builder.archive, builder.limit, reserve_tokens=0)
    return view_builder.build(view, tools)

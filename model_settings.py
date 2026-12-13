"""Desktop-owned preferences. Dispatch snapshots are kept with jobs, not read from prompts."""
import json
import os
import re
import tempfile
from pathlib import Path

PREFERENCES = Path(__file__).resolve().parent / "state" / "dispatch.json"
DEFAULT_MODEL = "gpt-6.3-astra"
DEFAULT_EFFORT = "xhigh"
EFFORTS = {"low":"低", "medium":"中", "high":"高", "xhigh":"极高", "max":"最高"}
MODEL_ID = re.compile(r"gpt-[0-9][a-z0-9.-]{0,62}")


def catalog():
    cache = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex") / "models_cache.json"
    result = {}
    try:
        models = json.loads(cache.read_text(encoding="utf-8-sig"))["models"]
        for model in models:
            slug = model["slug"]
            if model.get("visibility") != "list" or not MODEL_ID.fullmatch(slug):
                continue
            levels = {x["effort"] for x in model["supported_reasoning_levels"]}
            options = [x for x in EFFORTS if x in levels]
            if options:
                result[slug] = options
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    # An older CLI can replace the shared catalog. Never silently downgrade.
    result.setdefault(DEFAULT_MODEL, list(EFFORTS))
    return result


def validate(model, effort):
    if not MODEL_ID.fullmatch(model) or effort not in catalog().get(model, ()):
        raise ValueError(f"模型或推理强度不可用：{model} / {effort}。请检查本机模型设置。")


def policy():
    try:
        prefs = json.loads(PREFERENCES.read_text(encoding="utf-8"))
        model, effort, raise_ok = prefs["model"], prefs["reasoning_effort"], prefs["allow_higher"]
        if type(raise_ok) is not bool:
            raise ValueError("模型设置格式错误")
    except FileNotFoundError:
        model, effort, raise_ok = DEFAULT_MODEL, DEFAULT_EFFORT, True
    validate(model, effort)
    levels = catalog()[model]
    return dict(model=model, reasoning_effort=effort, allow_higher=raise_ok,
                allowed_efforts=levels[levels.index(effort):] if raise_ok else [effort])


def save(model, effort, allow_higher):
    validate(model, effort)
    PREFERENCES.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=PREFERENCES.parent, encoding="utf-8", delete=False) as f:
        json.dump(dict(model=model, reasoning_effort=effort, allow_higher=allow_higher), f)
    try:
        os.replace(f.name, PREFERENCES)
    finally:
        Path(f.name).unlink(missing_ok=True)


def resolve(plan):
    rule = policy()
    settings = []
    for item in [plan, *plan.tasks]:
        if item.model is not None and item.model != rule["model"]:
            raise ValueError(f"桌面端已指定 {rule['model']}，请省略 model 或使用相同值")
        if item.reasoning_effort is not None and item.reasoning_effort not in rule["allowed_efforts"]:
            raise ValueError(f"桌面端允许的 reasoning_effort 为 {rule['allowed_efforts']}，请按此派工")
    for task in plan.tasks:
        effort = task.reasoning_effort or plan.reasoning_effort or rule["reasoning_effort"]
        settings.append(dict(role=task.role, model=rule["model"], reasoning_effort=effort))
    return settings

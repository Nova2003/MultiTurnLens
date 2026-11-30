"""Versioned scenario oracle. It consumes authored events only."""

from copy import deepcopy
from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Annotated, Literal

Op = Literal[
    "add",
    "modify",
    "delete",
    "relax",
    "tighten",
    "conflict",
    "goal",
    "scope",
    "switch",
    "return",
    "correct",
    "ambiguous",
    "prefer",
    "fact",
    "status",
]
KEYS = {"目的地", "预算", "天数", "交通", "住宿", "活动", "人数", "出发地"}


class Event(BaseModel):
    model_config = ConfigDict(extra="forbid")
    op: Op
    key: str = Field(default="", max_length=40)
    value: str = Field(default="", max_length=240)
    scope: str = Field(default="trip", max_length=40)
    priority: Literal["hard", "soft"] = "hard"


class JudgmentDimension(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=40)
    category: str = Field(default="", max_length=40)
    criterion: str = Field(min_length=1, max_length=800)


class Turn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=5000)
    events: list[Event] = Field(default_factory=list, max_length=24)
    reply_equals: str | None = Field(default=None, min_length=1, max_length=2400)
    state_field: str = Field(default="", max_length=160, pattern=r"^(?:[\w-]+(?:\.[\w-]+)*)?$")
    state_value: str | int | float | bool | None = None
    required: list[str] = Field(default_factory=list, max_length=32)
    request_cues: list[str] = Field(default_factory=list, max_length=32)
    dimensions: list[JudgmentDimension] = Field(default_factory=list, max_length=4)
    alternatives: list[str] = Field(default_factory=list, max_length=8)
    expected: str = Field(
        default="更新模拟行程，遵守所有当前有效的硬条件", max_length=800
    )

    @model_validator(mode="after")
    def distinct_dimensions(self):
        if len({d.name for d in self.dimensions}) != len(self.dimensions):
            raise ValueError("本轮评分项名称不能重复")
        return self


Topic = Annotated[str, Field(max_length=48)]
Pressure = Annotated[str, Field(min_length=1, max_length=40)]


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,60}$")
    title: str = Field(min_length=1, max_length=100)
    topic: Topic = ""
    pressures: list[Pressure] = Field(default_factory=list, max_length=16)
    family: str = Field(min_length=1, max_length=60)
    split: Literal["dev", "validation", "test"]
    difficulty: Literal["正常", "困难", "边界", "歧义"]
    goal: str = Field(min_length=1, max_length=200)
    persona: str = Field(default="自主出行的旅客", max_length=100)
    domain: Literal["travel", "analytics", "general"] = "travel"
    data_table: Literal["titanic", "tips", "orders", "tickets"] = "titanic"
    source: Literal["self_generated", "manual_candidate"] = "self_generated"
    version: int = Field(default=1, ge=1)
    turns: list[Turn] = Field(min_length=1, max_length=24)
    termination: str = "完成末轮；审核所有硬条件与动作"
    review: str = "等待人工复核"

    @model_validator(mode="after")
    def check_events(self):
        for t in self.turns:
            if self.domain == "general" and "expected" not in t.model_fields_set:
                t.expected = "完成用户本轮已明确提出的请求，保留仍有效的条件。"
            if self.domain != "general" and not t.events:
                raise ValueError("此场景每轮需要至少一个意图变更")
            for e in t.events:
                if self.domain == "general" and "scope" not in e.model_fields_set:
                    e.scope = "global"
                if (
                    e.op
                    in (
                        "add",
                        "modify",
                        "delete",
                        "relax",
                        "tighten",
                        "correct",
                        "prefer",
                        "fact",
                        "conflict",
                        "ambiguous",
                    )
                    and not e.key
                ):
                    raise ValueError("意图事件需要条件名称")
                if e.op not in ("delete",) and not e.value.strip():
                    raise ValueError("意图事件需要有效值")
        return self


def states(scenario):
    s = {
        "goal": scenario.goal,
        "scope": "global" if scenario.domain == "general" else "trip",
        "active": {},
        "expired": [],
        "preferences": {},
        "facts": {},
        "pending": {},
        "status": "active" if scenario.domain == "general" else "planning",
        "history": [],
    }
    for number, turn in enumerate(scenario.turns, 1):
        for e in turn.events:
            key = e.scope + "/" + e.key
            item = {
                "key": e.key,
                "value": e.value,
                "scope": e.scope,
                "priority": e.priority,
                "turn": number,
            }
            if e.op in ("add", "modify", "delete", "relax", "tighten", "correct"):
                if e.op in ("modify", "relax", "tighten") and e.value.startswith(
                    ("+", "-")
                ):
                    prior = s["active"].get(key, {})
                    try:
                        item["value"] = str(int(prior["value"]) + int(e.value))
                    except (ValueError, KeyError):
                        s["pending"][key] = item
                        s["history"].append({"turn": number, **e.model_dump()})
                        continue
                if key in s["active"]:
                    s["expired"].append({**s["active"].pop(key), "until": number})
                s["pending"].pop(key, None)
                if e.op != "delete":
                    s["active"][key] = item
            elif e.op in ("switch", "return", "scope"):
                s["scope"] = e.value
            elif e.op in ("ambiguous", "conflict"):
                s["pending"][key] = item
            elif e.op == "goal":
                s["goal"] = e.value
                s["scope"] = e.scope
            elif e.op == "status":
                s["status"] = e.value
            else:
                s["preferences" if e.op == "prefer" else "facts"][key] = item
            s["history"].append({"turn": number, **e.model_dump()})
        yield deepcopy(s)


def visible(state, field="active"):
    return {
        r["key"]: r["value"]
        for r in state[field].values()
        if r["scope"] in ("global", state["scope"])
        and (field != "active" or r["priority"] == "hard")
    }


def signature(state):
    return (
        state["goal"],
        state["scope"],
        state["status"],
        *(
            sorted(visible(state, k).items())
            for k in ("active", "pending", "preferences", "facts")
        ),
    )


def generated_turn(text, events, **kwargs):
    return Turn(
        text=text,
        events=[Event(op=o, key=k, value=v, scope=s) for o, k, v, s in events],
        **kwargs,
    )

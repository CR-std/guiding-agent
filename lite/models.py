"""Small Pydantic data objects for the lite guide agent.

Only three core objects are kept: Preferences, TripPlan, and DayPlan.
Their data is intentionally close to what the model can submit through
`submit_plan`; no database models or solver structures are included.
"""

from __future__ import annotations

from datetime import date, datetime, time
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, field_validator, model_validator

SHANGHAI = ZoneInfo("Asia/Shanghai")
TransportMode = Literal["walk", "transit", "taxi"]
BudgetCover = Literal["tickets", "transport", "meals"]
CostCategory = Literal["tickets", "transport", "meals", "other"]
Pace = Literal["relaxed", "standard", "packed"]
PlanStatus = Literal["checked", "needs_verification"]


def _local_time(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=SHANGHAI)
    return value.astimezone(SHANGHAI)


class Party(BaseModel):
    adults: int = Field(default=1, ge=1, le=20, description="成人人数")
    children: int = Field(default=0, ge=0, le=20, description="儿童人数")

    @property
    def size(self) -> int:
        return self.adults + self.children


class Budget(BaseModel):
    amount_minor: int = Field(
        ge=0,
        description="预算金额，单位人民币分（例如 1500 元 = 150000）",
    )
    scope: Literal["per_person", "party_trip"] = Field(
        default="party_trip", description="按每人还是全团计"
    )
    basis: Literal["whole_trip", "per_day"] = Field(
        default="whole_trip", description="整段行程还是每天计"
    )
    covers: list[BudgetCover] = Field(
        default_factory=lambda: ["tickets", "transport", "meals"],
        description="预算包含的项目",
    )
    hard_limit: bool = Field(default=True, description="是否为硬性上限")


class Appointment(BaseModel):
    date: date
    start: time
    end: time
    name: str
    place: str | None = None

    @model_validator(mode="after")
    def _ordered(self) -> "Appointment":
        if self.end <= self.start:
            raise ValueError("预约结束时间必须晚于开始时间")
        return self


class Preferences(BaseModel):
    city: str | None = None
    dates: list[date] = Field(default_factory=list)
    start_place: str | None = Field(
        default=None,
        description=(
            "第 1 天到达的机场/火车站或其他出发点；第 2 天起从酒店出发。"
            "未提供时可用酒店"
        ),
    )
    hotel: str | None = Field(
        default=None,
        description=(
            "住宿酒店、民宿，或用户只给的住宿区域；可以是区域名，"
            "不要求具体酒店。除最后一天有返程外，每天最后回到这里"
        ),
    )
    arrival_time: time | None = Field(
        default=None,
        description="第1天去程到达目的地机场/火车站的时间",
    )
    return_place: str | None = Field(
        default=None,
        description="最后一天返程的机场/火车站；未提供时可沿用 start_place",
    )
    return_time: time | None = Field(
        default=None,
        description="最后一天返程车次/航班从目的地机场/火车站的出发时间",
    )
    party: Party = Field(default_factory=Party)
    budget: Budget | None = None
    daily_start: time = Field(default=time(9, 0), description="希望每天开始时间")
    daily_end: time = Field(default=time(18, 0), description="希望每天结束时间")
    interests: list[str] = Field(default_factory=list)
    transport: list[TransportMode] = Field(
        default_factory=lambda: ["walk", "transit"],
        description="允许的交通方式；默认步行+公交/地铁，打车需用户明确允许",
    )
    pace: Pace = "standard"
    must_visit: list[str] = Field(default_factory=list)
    avoid: list[str] = Field(default_factory=list)
    appointments: list[Appointment] = Field(default_factory=list)
    locked_items: list[str] = Field(default_factory=list)
    max_daily_walk_m: int | None = Field(
        default=None, ge=0, description="每日步行上限（米），留空不限"
    )
    notes: str | None = None
    revision: int = 1

    @field_validator("dates")
    @classmethod
    def _sort_dates(cls, value: list[date]) -> list[date]:
        return sorted(dict.fromkeys(value))

    @field_validator("transport")
    @classmethod
    def _nonempty_transport(cls, value: list[TransportMode]) -> list[TransportMode]:
        if not value:
            raise ValueError("至少允许一种交通方式")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def _window_order(self) -> "Preferences":
        if self.daily_end <= self.daily_start:
            raise ValueError("每天结束时间必须晚于开始时间")
        return self

    def summary(self) -> str:
        dates = "、".join(d.isoformat() for d in self.dates) or "未指定"
        party = f"{self.party.adults} 成人"
        if self.party.children:
            party += f" + {self.party.children} 儿童"
        budget = (
            f"{self.budget.amount_minor / 100:.0f} 元"
            f"（{'每人' if self.budget.scope == 'per_person' else '全团'}，"
            f"{'每天' if self.budget.basis == 'per_day' else '整段'}，"
            f"含 {'/'.join(self.budget.covers)}）"
            if self.budget
            else "未指定"
        )
        lines = [
            f"城市：{self.city or '未指定'}",
            f"日期：{dates}",
            f"第1天到达/出发点：{self.start_place or '未指定'}",
            f"第1天到达时间：{self.arrival_time.strftime('%H:%M') if self.arrival_time else '未指定'}",
            (
                "最后一天返程："
                f"{self.return_place or (self.start_place if self.return_time else None) or '未指定'}"
                f"（{self.return_time.strftime('%H:%M') if self.return_time else '时间未指定'}）"
            ),
            f"酒店：{self.hotel or '未指定'}",
            f"人数：{party}",
            f"预算：{budget}",
            f"每天时间：{self.daily_start.strftime('%H:%M')}–{self.daily_end.strftime('%H:%M')}",
            f"交通：{', '.join(self.transport)}",
            f"兴趣：{'、'.join(self.interests) or '未指定'}",
            f"节奏：{self.pace}",
            f"必去：{'、'.join(self.must_visit) or '无'}；避开：{'、'.join(self.avoid) or '无'}",
            f"每日步行上限：{self.max_daily_walk_m if self.max_daily_walk_m is not None else '不限'}",
            f"预约：{len(self.appointments)} 项；锁定活动：{', '.join(self.locked_items) or '无'}",
            f"需求版本：{self.revision}",
        ]
        if self.notes:
            lines.append(f"补充：{self.notes}")
        return "\n".join(lines)


class PreferencesPatch(BaseModel):
    """Only fields explicitly mentioned by the user should be sent."""

    city: str | None = Field(default=None, description="城市名")
    dates: list[date] | None = Field(default=None, description="行程日期")
    start_place: str | None = Field(
        default=None,
        description="第1天到达的机场/火车站或其他出发点；第2天起从酒店出发",
    )
    hotel: str | None = Field(
        default=None,
        description=(
            "住宿酒店/民宿或住宿区域（可为区域名，不要求具体酒店）；"
            "除最后一天有返程外每天最后回到这里"
        ),
    )
    arrival_time: time | None = Field(
        default=None, description="第1天去程到达目的地机场/火车站的时间"
    )
    return_place: str | None = Field(
        default=None, description="最后一天返程的机场/火车站；未提供时可沿用 start_place"
    )
    return_time: time | None = Field(
        default=None, description="最后一天返程从目的地机场/火车站的出发时间"
    )
    party: Party | None = None
    budget: Budget | None = None
    daily_start: time | None = None
    daily_end: time | None = None
    interests: list[str] | None = None
    transport: list[TransportMode] | None = None
    pace: Pace | None = None
    must_visit: list[str] | None = None
    avoid: list[str] | None = None
    appointments: list[Appointment] | None = None
    locked_items: list[str] | None = None
    max_daily_walk_m: int | None = None
    notes: str | None = None


class CostRange(BaseModel):
    lower_minor: int | None = Field(default=None, ge=0, description="人民币分")
    upper_minor: int | None = Field(default=None, ge=0, description="人民币分")
    basis: Literal["per_person", "per_group"] = "per_person"
    note: str | None = None


class PlanItem(BaseModel):
    item_id: str = Field(description="本次行程内唯一 ID，例如 d1-chenjiaci")
    kind: Literal["visit", "meal", "appointment", "checkin", "other"] = Field(
        default="visit",
        description=(
            "visit=游览；meal=餐休；appointment=固定预约；"
            "checkin=第1天到达后到酒店/住宿区域放行李/入住；other=其他"
        ),
    )
    name: str = Field(description="地点或活动名称")
    start: time = Field(description="开始时间，Asia/Shanghai")
    end: time = Field(description="结束时间，Asia/Shanghai")
    poi_id: str | None = Field(default=None, description="高德 POI ID")
    longitude: float | None = None
    latitude: float | None = None
    reason: str | None = None
    opening_status: Literal["known", "unknown", "closed"] = "unknown"
    opening_start: time | None = None
    opening_end: time | None = None
    last_entry: time | None = None
    reservation_status: Literal["not_required", "required", "unknown"] = "unknown"
    reservation_confirmed: bool | None = None
    cost: CostRange | None = None
    source_ids: list[str] = Field(default_factory=list, description="必须引用工具返回的 source_ids")
    locked: bool = False
    completed: bool = False
    note: str | None = None

    @model_validator(mode="after")
    def _time_order(self) -> "PlanItem":
        if self.end <= self.start:
            raise ValueError("活动结束时间必须晚于开始时间")
        return self


class TravelLeg(BaseModel):
    from_id: str = Field(description='"start" 或前一项 item_id')
    to_id: str = Field(description='后一项 item_id 或 "end"')
    mode: TransportMode
    duration_min: int = Field(ge=0)
    distance_m: int | None = Field(default=None, ge=0)
    walk_m: int | None = Field(default=None, ge=0)
    cost: CostRange | None = None
    source_ids: list[str] = Field(default_factory=list)
    status: Literal["ok", "estimated", "unknown"] = "estimated"
    note: str | None = Field(
        default=None,
        description="备注；地铁/公交路段写清线路和上、下车站",
    )


class DayPlan(BaseModel):
    date: date
    start_anchor: str = Field(description="当天出发锚点（从哪出发）")
    end_anchor: str = Field(
        description="当天返回锚点（应包含酒店或住宿区域名称）"
    )
    items: list[PlanItem] = Field(default_factory=list)
    legs: list[TravelLeg] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _item_times(self) -> "DayPlan":
        ordered = sorted(self.items, key=lambda item: item.start)
        if ordered != self.items:
            # Sorting is harmless and makes display/check deterministic.
            self.items = ordered
        return self


class TripPlan(BaseModel):
    preference_revision: int = Field(description="提交时当前需求版本号；必须等于 Preferences.revision")
    days: list[DayPlan] = Field(min_length=1)
    assumptions: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    summary: str | None = None

    def all_source_ids(self) -> set[str]:
        ids: set[str] = set()
        for day in self.days:
            for item in day.items:
                ids.update(item.source_ids)
            for leg in day.legs:
                ids.update(leg.source_ids)
        return ids


class SourceRecord(BaseModel):
    source_id: str
    kind: Literal["map", "web"]
    provider: str
    title: str
    url: str | None = None
    query: str | None = None
    provider_record_id: str | None = None
    retrieved_at: datetime
    excerpt: str | None = None


class CheckIssue(BaseModel):
    code: str
    severity: Literal["error", "warning"]
    message: str
    day: date | None = None
    item_id: str | None = None


class BudgetSummary(BaseModel):
    limit_minor: int | None = None
    known_lower_minor: int = 0
    known_upper_minor: int = 0
    unknown_cost_items: list[str] = Field(default_factory=list)
    within_limit: bool | None = None
    basis_note: str | None = None


class CheckResult(BaseModel):
    issues: list[CheckIssue] = Field(default_factory=list)
    budget_summary: BudgetSummary | None = None

    @property
    def errors(self) -> list[CheckIssue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> list[CheckIssue]:
        return [issue for issue in self.issues if issue.severity == "warning"]


class StoredPlan(BaseModel):
    plan: TripPlan
    status: PlanStatus
    issues: list[CheckIssue] = Field(default_factory=list)
    budget_summary: BudgetSummary | None = None
    checked_at: datetime = Field(default_factory=lambda: datetime.now(SHANGHAI))
    revision: int

    @property
    def warnings(self) -> list[CheckIssue]:
        return [issue for issue in self.issues if issue.severity == "warning"]

    @property
    def sources(self) -> list[str]:
        return sorted(self.plan.all_source_ids())


def combine_issues(plan: TripPlan, result: CheckResult) -> list[CheckIssue]:
    """Keep checker issues and the model's own warnings in one display list."""

    out = list(result.issues)
    for warning in plan.warnings:
        out.append(
            CheckIssue(
                code="MODEL_WARNING",
                severity="warning",
                message=warning,
            )
        )
    return out

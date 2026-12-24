"""Deterministic basic checks for `submit_plan`.

This is deliberately a plain Python function, not a second agent or service.
It checks structure, time/transport consistency, opening/reservation claims,
budget arithmetic, user constraints and obvious information gaps.
"""

from __future__ import annotations

import re
from datetime import date, time

from .models import (
    BudgetSummary,
    CheckIssue,
    CheckResult,
    PlanItem,
    Preferences,
    StoredPlan,
    TravelLeg,
    TripPlan,
)

_KEY_ATTRACTIONS = ("博物馆", "美术馆", "乐园", "主题公园", "海洋馆", "动物园")
_PUNCT = re.compile(r"[\s·•,，。.;；:：()（）\[\]【】\-—_/\\]+")


def _norm(value: str | None) -> str:
    return _PUNCT.sub("", (value or "").casefold())


def _contains(needle: str | None, haystack: str | None) -> bool:
    q = _norm(needle)
    a = _norm(haystack)
    return bool(q) and bool(a) and q in a


def _same_anchor(left: str | None, right: str | None) -> bool:
    a, b = _norm(left), _norm(right)
    return bool(a) and a == b


def _minutes(value: time) -> int:
    return value.hour * 60 + value.minute


def _format_minutes(value: int) -> str:
    return f"{value // 60:02d}:{value % 60:02d}"


def _return_buffer_minutes(place: str | None) -> int:
    """Conservative arrival buffer before a return departure.

    The app cannot know the exact train/flight, so it uses a visible
    heuristic: 2 hours for airports, 60 minutes for stations/other places.
    """

    text = _norm(place)
    if "机场" in text or "airport" in text:
        return 120
    return 60


def _item_minutes(item: PlanItem) -> int:
    return _minutes(item.end) - _minutes(item.start)


def _match_any(needle: str, haystack: str | None) -> bool:
    # For places such as "广州塔" versus "广州塔（西塔）", one-way containment
    # is enough; the user's wording must still be present in the plan.
    return _contains(needle, haystack)


def _leg_walk_distance(leg: TravelLeg) -> int | None:
    if leg.mode == "walk":
        return leg.walk_m if leg.walk_m is not None else leg.distance_m
    if leg.mode == "transit":
        return leg.walk_m
    return 0


def _leg_key(leg: TravelLeg) -> tuple[str, str]:
    return (leg.from_id, leg.to_id)


def _effective_previous(previous_plan: StoredPlan | TripPlan | None) -> TripPlan | None:
    if isinstance(previous_plan, StoredPlan):
        return previous_plan.plan
    return previous_plan


def _check_appointments(
    preferences: Preferences, plan: TripPlan, add
) -> None:
    for appointment in preferences.appointments:
        day = next((d for d in plan.days if d.date == appointment.date), None)
        matched = False
        if day is not None:
            for item in day.items:
                if item.start != appointment.start or item.end != appointment.end:
                    continue
                if _norm(appointment.name) in _norm(item.name) or _norm(
                    item.name
                ) in _norm(appointment.name):
                    matched = True
                    break
        if not matched:
            add(
                "APPOINTMENT_MISSING",
                "error",
                f"预约「{appointment.name}」{appointment.date} "
                f"{appointment.start.strftime('%H:%M')}–{appointment.end.strftime('%H:%M')} "
                "未在行程中保留",
                day=appointment.date,
            )


def _check_locked_items(
    preferences: Preferences,
    plan: TripPlan,
    previous: TripPlan | None,
    add,
) -> None:
    new_items: dict[str, tuple[date, PlanItem]] = {}
    for day in plan.days:
        for item in day.items:
            new_items[item.item_id] = (day.date, item)

    old_items: dict[str, tuple[date, PlanItem]] = {}
    required: set[str] = set(preferences.locked_items)
    completed_ids: set[str] = set()
    if previous is not None:
        for day in previous.days:
            for item in day.items:
                old_items[item.item_id] = (day.date, item)
                if item.locked:
                    required.add(item.item_id)
                if item.completed:
                    required.add(item.item_id)
                    completed_ids.add(item.item_id)

    for item_id in required:
        if item_id not in new_items:
            message = (
                "已完成的活动"
                if item_id in completed_ids
                else "锁定/预约活动"
            )
            add(
                "LOCKED_ITEM_MISSING",
                "error",
                f"{message}「{item_id}」在修改后的行程中丢失",
            )
            continue
        if item_id in old_items:
            old_date, old_item = old_items[item_id]
            new_date, new_item = new_items[item_id]
            changed = (
                old_date != new_date
                or old_item.start != new_item.start
                or old_item.end != new_item.end
                or _norm(old_item.name) != _norm(new_item.name)
            )
            if changed:
                add(
                    "LOCKED_ITEM_CHANGED",
                    "error",
                    f"锁定/已完成活动「{old_item.name}」的时间、日期或名称被改动",
                    day=new_date,
                    item_id=item_id,
                )


def _check_opening(item: PlanItem, day: date, add) -> None:
    if item.opening_status == "closed":
        add(
            "OPENING_CLOSED",
            "error",
            f"「{item.name}」在 {day.isoformat()} 标记为关闭",
            day=day,
            item_id=item.item_id,
        )
    elif item.opening_status == "unknown":
        add(
            "OPENING_UNKNOWN",
            "warning",
            f"「{item.name}」开放时间尚未核实",
            day=day,
            item_id=item.item_id,
        )
    else:
        if item.opening_start is None and item.opening_end is None:
            add(
                "OPENING_DATA_INCOMPLETE",
                "warning",
                f"「{item.name}」标注开放时间已知，但没有给出门窗信息",
                day=day,
                item_id=item.item_id,
            )
        if item.opening_start is not None and _minutes(item.start) < _minutes(
            item.opening_start
        ):
            add(
                "OPENING_OUTSIDE",
                "error",
                f"「{item.name}」安排 {item.start.strftime('%H:%M')} 早于开场 "
                f"{item.opening_start.strftime('%H:%M')}",
                day=day,
                item_id=item.item_id,
            )
        if item.opening_end is not None and _minutes(item.end) > _minutes(
            item.opening_end
        ):
            add(
                "OPENING_OUTSIDE",
                "error",
                f"「{item.name}」安排到 {item.end.strftime('%H:%M')} 晚于闭馆 "
                f"{item.opening_end.strftime('%H:%M')}",
                day=day,
                item_id=item.item_id,
            )
        if item.last_entry is not None and _minutes(item.start) > _minutes(
            item.last_entry
        ):
            add(
                "LAST_ENTRY_MISSED",
                "error",
                f"「{item.name}」入场时间晚于最晚入场 "
                f"{item.last_entry.strftime('%H:%M')}",
                day=day,
                item_id=item.item_id,
            )

    if item.reservation_status == "required" and item.reservation_confirmed is not True:
        # The application is read-only and never books tickets. A reservation
        # requirement must be surfaced to the visitor, but it must not make a
        # plan impossible to submit; the user can decide whether to book.
        add(
            "RESERVATION_UNCONFIRMED",
            "warning",
            f"「{item.name}」需要预约，当前尚未确认；请按官方渠道自行预约",
            day=day,
            item_id=item.item_id,
        )
    elif item.reservation_status == "unknown":
        add(
            "RESERVATION_UNKNOWN",
            "warning",
            f"「{item.name}」是否需要预约尚未核实",
            day=day,
            item_id=item.item_id,
        )


def _budget_summary(
    preferences: Preferences,
    plan: TripPlan,
    add,
) -> BudgetSummary | None:
    """Return a recomputed budget summary; no trust is placed in model arithmetic."""

    budget = preferences.budget
    if budget is None:
        add(
            "BUDGET_NOT_SET",
            "warning",
            "尚未设置预算，无法核对总价",
        )
        return None

    party_size = preferences.party.size
    period_count = len(preferences.dates) or len(plan.days)
    limit = budget.amount_minor
    if budget.scope == "per_person":
        limit *= party_size
    if budget.basis == "per_day":
        limit *= max(1, period_count)

    covered = set(budget.covers)
    lower = 0
    upper = 0
    unknown: list[str] = []
    by_category: dict[str, list[str]] = {}

    def add_cost(
        category: str,
        label: str,
        cost,
        *,
        per_person_default: bool,
    ) -> None:
        nonlocal lower, upper
        if category not in covered:
            return
        if cost is None or cost.lower_minor is None or cost.upper_minor is None:
            unknown.append(f"{label}（{category}）")
            by_category.setdefault(category, []).append(label)
            return
        factor = 1
        if cost.basis == "per_person" or (
            cost.basis not in ("per_person", "per_group") and per_person_default
        ):
            factor = party_size
        lower += cost.lower_minor * factor
        upper += cost.upper_minor * factor

    for day in plan.days:
        for item in day.items:
            category = {
                "visit": "tickets",
                "meal": "meals",
                "appointment": "other",
                "checkin": "other",
                "other": "other",
            }.get(item.kind, "other")
            add_cost(
                category,
                f"{day.date.isoformat()} {item.name}",
                item.cost,
                per_person_default=True,
            )
        for leg in day.legs:
            if leg.mode == "walk":
                # Walking is free; absence of a cost object is not unknown.
                continue
            add_cost(
                "transport",
                f"{day.date.isoformat()} {leg.from_id}→{leg.to_id}（{leg.mode}）",
                leg.cost,
                per_person_default=True,
            )

    if unknown:
        add(
            "BUDGET_UNKNOWN",
            "warning",
            "以下费用未知，不能证明总价一定在预算内："
            + "、".join(unknown[:12])
            + ("等" if len(unknown) > 12 else ""),
        )
    if lower > limit:
        add(
            "BUDGET_LIMIT_EXCEEDED",
            "error" if budget.hard_limit else "warning",
            f"已知最低费用 {lower / 100:.2f} 元超过预算上限 {limit / 100:.2f} 元",
        )
    elif upper > limit:
        add(
            "BUDGET_UPPER_MAY_EXCEED",
            "warning",
            f"预算上限 {limit / 100:.2f} 元，而费用估算上限为 {upper / 100:.2f} 元",
        )

    within: bool | None
    if lower > limit:
        within = False
    elif upper <= limit and not unknown:
        within = True
    else:
        within = None
    return BudgetSummary(
        limit_minor=limit,
        known_lower_minor=lower,
        known_upper_minor=upper,
        unknown_cost_items=unknown,
        within_limit=within,
        basis_note=(
            f"按{'每人' if budget.scope == 'per_person' else '全团'}、"
            f"{'每天' if budget.basis == 'per_day' else '整段'}、"
            f"包含 {'/'.join(budget.covers)} 计算；上限 {limit / 100:.0f} 元"
        ),
    )


def check_plan(
    preferences: Preferences,
    plan: TripPlan,
    sources: dict,
    previous_plan: StoredPlan | TripPlan | None = None,
    *,
    today: date | None = None,
) -> CheckResult:
    issues: list[CheckIssue] = []
    budget_summary: BudgetSummary | None = None

    def add(
        code: str,
        severity: str,
        message: str,
        *,
        day: date | None = None,
        item_id: str | None = None,
    ) -> None:
        issues.append(
            CheckIssue(
                code=code,
                severity=severity,  # type: ignore[arg-type]
                message=message,
                day=day,
                item_id=item_id,
            )
        )

    if not preferences.city:
        add("CITY_MISSING", "warning", "城市尚未确认")
    if not preferences.dates:
        add("DATES_MISSING", "warning", "行程日期尚未确认，按提交的日期作为草案")
    if not preferences.start_place and not preferences.hotel:
        add("START_MISSING", "warning", "出发地点和酒店都未指定")
    if preferences.arrival_time is not None and not preferences.start_place:
        add(
            "ARRIVAL_PLACE_MISSING",
            "warning",
            "提供了第1天到达时间，但没有到达机场/火车站",
        )
    return_requested = bool(preferences.return_time or preferences.return_place)
    return_place = preferences.return_place or (
        preferences.start_place if return_requested else None
    )
    if preferences.return_time is not None and not preferences.return_place:
        if preferences.start_place:
            add(
                "RETURN_PLACE_ASSUMED",
                "warning",
                f"未提供返程机场/火车站，按到达点「{preferences.start_place}」校验",
            )
        else:
            add(
                "RETURN_PLACE_MISSING",
                "error",
                "提供了返程时间，但没有返程机场/火车站或到达点可推断",
            )
    if plan.preference_revision != preferences.revision:
        add(
            "PREFERENCE_REVISION_MISMATCH",
            "error",
            f"需求版本已变化（提交 {plan.preference_revision}，当前 {preferences.revision}），请重新提交",
        )

    plan_dates = [day.date for day in plan.days]
    if len(plan_dates) != len(set(plan_dates)):
        add("DAY_DUPLICATED", "error", "行程中出现了重复日期")
    if plan_dates != sorted(plan_dates):
        add("DAYS_UNORDERED", "error", "行程日期必须按时间升序提交")
    if preferences.dates:
        if sorted(plan_dates) != list(preferences.dates):
            add(
                "DAYS_MISMATCH",
                "error",
                f"行程日期 {', '.join(plan_dates)} 与需求日期 "
                f"{', '.join(preferences.dates)} 不一致",
            )
    elif plan_dates:
        add(
            "DATES_ASSUMED",
            "warning",
            f"按提交日期 {', '.join(plan_dates)} 生成草案；需用户确认",
        )
    if today is not None and any(day < today for day in plan_dates):
        add("PAST_DATE", "warning", "行程包含已经过去的日期")

    source_ids = set(sources)
    previous = _effective_previous(previous_plan)
    old_items: dict[str, tuple[date, PlanItem]] = {}
    if previous is not None:
        for day in previous.days:
            for item in day.items:
                old_items[item.item_id] = (day.date, item)
    new_items: dict[str, tuple[date, PlanItem]] = {}
    seen_meals: dict[str, tuple[date, PlanItem]] = {}
    seen_visits: dict[str, tuple[date, PlanItem]] = {}

    for day_index, day in enumerate(plan.days):
        hotel = preferences.hotel
        arrival = preferences.start_place
        last_day_with_return = (
            day_index == len(plan.days) - 1 and return_requested
        )
        day_minutes = _minutes(preferences.daily_start)
        if day_index == 0 and preferences.arrival_time is not None:
            day_minutes = max(
                day_minutes, _minutes(preferences.arrival_time)
            )
        items = day.items
        if not day.start_anchor.strip() or not day.end_anchor.strip():
            add(
                "ANCHOR_MISSING",
                "error",
                f"{day.date.isoformat()} 缺少出发或返回锚点",
                day=day.date,
            )
        if not items:
            add(
                "DAY_EMPTY",
                "warning",
                f"{day.date.isoformat()} 没有安排任何游览或餐休",
                day=day.date,
            )

        previous_item: PlanItem | None = None
        for item in items:
            if item.item_id in new_items:
                add(
                    "ITEM_ID_DUPLICATED",
                    "error",
                    f"活动 ID「{item.item_id}」重复",
                    day=day.date,
                    item_id=item.item_id,
                )
            new_items[item.item_id] = (day.date, item)
            for source_id in item.source_ids:
                if source_id not in source_ids:
                    add(
                        "SOURCE_NOT_FOUND",
                        "error",
                        f"「{item.name}」引用了不存在的来源 {source_id}",
                        day=day.date,
                        item_id=item.item_id,
                    )
            if item.kind in {"visit", "meal"} and not item.source_ids:
                add(
                    "SOURCE_MISSING",
                    "error",
                    f"「{item.name}」没有来源引用",
                    day=day.date,
                    item_id=item.item_id,
                )
            if item.kind == "meal":
                meal_keys = {"name:" + _norm(item.name)}
                if item.poi_id:
                    meal_keys.add("poi:" + item.poi_id.casefold())
                duplicate = next(
                    (seen_meals[key] for key in meal_keys if key in seen_meals),
                    None,
                )
                if duplicate is not None:
                    first_day, first_item = duplicate
                    add(
                        "REPEATED_MEAL",
                        "error",
                        f"「{item.name}」与 {first_day.isoformat()} 的"
                        f"「{first_item.name}」重复；同一行程的餐厅不能重复",
                        day=day.date,
                        item_id=item.item_id,
                    )
                for meal_key in meal_keys:
                    seen_meals.setdefault(meal_key, (day.date, item))
            if item.kind == "visit":
                visit_keys = {"name:" + _norm(item.name)}
                if item.poi_id:
                    visit_keys.add("poi:" + item.poi_id.casefold())
                duplicate = next(
                    (
                        seen_visits[key]
                        for key in visit_keys
                        if key in seen_visits
                    ),
                    None,
                )
                if duplicate is not None:
                    first_day, first_item = duplicate
                    add(
                        "REPEATED_VISIT",
                        "error",
                        f"「{item.name}」与 {first_day.isoformat()} 的"
                        f"「{first_item.name}」重复；同一行程的游览地点不要重复",
                        day=day.date,
                        item_id=item.item_id,
                    )
                for visit_key in visit_keys:
                    seen_visits.setdefault(visit_key, (day.date, item))
            if item.kind in {"visit", "meal"} and (
                item.longitude is None or item.latitude is None
            ):
                add(
                    "COORDS_MISSING",
                    "warning",
                    f"「{item.name}」缺少经纬度，无法生成可靠导航",
                    day=day.date,
                    item_id=item.item_id,
                )
            if item.kind == "visit":
                stay = _item_minutes(item)
                if stay < 45:
                    add(
                        "SHORT_STAY",
                        "warning",
                        f"「{item.name}」仅安排 {stay} 分钟，偏短",
                        day=day.date,
                        item_id=item.item_id,
                    )
                elif any(key in item.name for key in _KEY_ATTRACTIONS) and stay < 90:
                    add(
                        "SHORT_KEY_STAY",
                        "warning",
                        f"「{item.name}」仅安排 {stay} 分钟，建议至少 90 分钟",
                        day=day.date,
                        item_id=item.item_id,
                    )
            if previous_item is not None and item.start < previous_item.end:
                add(
                    "TIME_OVERLAP",
                    "error",
                    f"「{previous_item.name}」与「{item.name}」时间重叠",
                    day=day.date,
                    item_id=item.item_id,
                )
            if item.start < preferences.daily_start:
                add(
                    "START_BEFORE_WINDOW",
                    "error",
                    f"「{item.name}」开始时间早于每天开始时间 "
                    f"{preferences.daily_start.strftime('%H:%M')}",
                    day=day.date,
                    item_id=item.item_id,
                )
            if (
                day_index == 0
                and preferences.arrival_time is not None
                and item.start < preferences.arrival_time
            ):
                add(
                    "BEFORE_ARRIVAL_TIME",
                    "error",
                    f"「{item.name}」开始于 {item.start.strftime('%H:%M')}，"
                    f"早于第1天到达时间 "
                    f"{preferences.arrival_time.strftime('%H:%M')}",
                    day=day.date,
                    item_id=item.item_id,
                )
            if item.end > preferences.daily_end:
                add(
                    "DAILY_WINDOW_OVERRUN",
                    "warning",
                    f"「{item.name}」结束于 {item.end.strftime('%H:%M')}，"
                    f"超过每天结束时间 {preferences.daily_end.strftime('%H:%M')}",
                    day=day.date,
                    item_id=item.item_id,
                )
            # item start must not be earlier than daily_start; day_minutes is
            # used for the first-leg arithmetic below.
            if item.kind != "checkin":
                _check_opening(item, day.date, add)
            previous_item = item

        if items:
            expected_pairs = (
                [("start", items[0].item_id)]
                + [
                    (items[i].item_id, items[i + 1].item_id)
                    for i in range(len(items) - 1)
                ]
                + [(items[-1].item_id, "end")]
            )
        else:
            expected_pairs = [("start", "end")]
        legs = {_leg_key(leg): leg for leg in day.legs}
        for leg in day.legs:
            if leg.from_id not in {"start"} | {i.item_id for i in items}:
                add(
                    "LEG_UNKNOWN_FROM",
                    "error",
                    f"交通段起点 {leg.from_id} 不是当天活动",
                    day=day.date,
                )
            if leg.to_id not in {"end"} | {i.item_id for i in items}:
                add(
                    "LEG_UNKNOWN_TO",
                    "error",
                    f"交通段终点 {leg.to_id} 不是当天活动",
                    day=day.date,
                )
            if not leg.source_ids:
                add(
                    "LEG_SOURCE_MISSING",
                    "error",
                    f"交通段 {leg.from_id}→{leg.to_id} 没有来源引用",
                    day=day.date,
                )
            for source_id in leg.source_ids:
                if source_id not in source_ids:
                    add(
                        "LEG_SOURCE_NOT_FOUND",
                        "error",
                        f"交通段 {leg.from_id}→{leg.to_id} 引用了不存在的来源 {source_id}",
                        day=day.date,
                    )
            if leg.mode not in preferences.transport:
                add(
                    "TRANSPORT_NOT_ALLOWED",
                    "error",
                    f"交通段使用了未允许的方式 {leg.mode}",
                    day=day.date,
                )
            if leg.mode == "walk":
                walk = _leg_walk_distance(leg)
                if walk is not None and walk > 1200:
                    add(
                        "LONG_WALK",
                        "warning",
                        f"交通段步行约 {walk} 米，超过舒适距离",
                        day=day.date,
                    )
            if leg.mode == "transit" and leg.walk_m is not None and leg.walk_m > 1500:
                add(
                    "LONG_TRANSIT_WALK",
                    "warning",
                    f"公交/地铁接驳步行约 {leg.walk_m} 米，偏长",
                    day=day.date,
                )
            if leg.status == "unknown":
                add(
                    "LEG_DURATION_UNKNOWN",
                    "warning",
                    f"交通段 {leg.from_id}→{leg.to_id} 时长未知",
                    day=day.date,
                )

        expected_keys = set(expected_pairs)
        actual_keys = set(legs)
        for left, right in expected_pairs:
            leg = legs.get((left, right))
            if leg is None:
                add(
                    "LEG_MISSING",
                    "error",
                    f"缺少交通段 {left}→{right}",
                    day=day.date,
                )
                continue
            left_item = next((i for i in items if i.item_id == left), None)
            right_item = next((i for i in items if i.item_id == right), None)
            if left == "start":
                gap = (
                    _minutes(right_item.start) - day_minutes
                    if right_item is not None
                    else leg.duration_min
                )
            elif right == "end":
                gap = leg.duration_min
            else:
                assert left_item is not None and right_item is not None
                gap = _minutes(right_item.start) - _minutes(left_item.end)
            if gap < leg.duration_min:
                deficit = leg.duration_min - gap
                if left == "start":
                    arrival_shortfall = (
                        day_index == 0
                        and preferences.arrival_time is not None
                        and right_item is not None
                        and _minutes(right_item.start)
                        < _minutes(preferences.arrival_time) + leg.duration_min
                    )
                    if arrival_shortfall:
                        add(
                            "ARRIVAL_TIME_SHORTFALL",
                            "error",
                            f"第1天 {preferences.arrival_time.strftime('%H:%M')} "
                            f"到达后，到「{right_item.name}」需要 "
                            f"{leg.duration_min} 分钟；当前最早时间不够",
                            day=day.date,
                        )
                    else:
                        # The daily start time is an assumption, not a booked
                        # appointment; an earlier departure is a warning, not a
                        # reason to delete or rewrite the day.
                        add(
                            "START_TIME_SHORTFALL",
                            "warning",
                            f"交通段 start→{right} 需要 {leg.duration_min} 分钟；"
                            f"按当前 {_format_minutes(day_minutes)} 开始约定，"
                            f"需要提前约 {max(deficit, 0)} 分钟出发",
                            day=day.date,
                        )
                elif deficit <= 15:
                    add(
                        "TRANSPORT_TIME_SHORTFALL",
                        "warning",
                        f"交通段 {left}→{right} 需要 {leg.duration_min} 分钟，"
                        f"当前只留了 {max(gap, 0)} 分钟，差约 {deficit} 分钟",
                        day=day.date,
                    )
                else:
                    add(
                        "TRANSPORT_TIME_SHORTFALL",
                        "error",
                        f"交通段 {left}→{right} 需要 {leg.duration_min} 分钟，"
                        f"但时间轴只留了 {max(gap, 0)} 分钟，差 {deficit} 分钟",
                        day=day.date,
                    )

        for leg_key in actual_keys - expected_keys:
            add(
                "LEG_EXTRA",
                "error",
                f"多出不属于相邻活动的交通段 {leg_key[0]}→{leg_key[1]}",
                day=day.date,
            )

        # Arrival at the day's final anchor is computed from the last item's
        # end plus the final leg. Overrun is a warning, not an instruction to
        # delete sights (user preference: accept moderate overrun).
        last_item = items[-1] if items else None
        end_leg = legs.get((last_item.item_id if last_item else "start", "end"))
        end_arrival_minutes = (
            (_minutes(last_item.end) if last_item else day_minutes)
            + (end_leg.duration_min if end_leg else 0)
        )
        if end_arrival_minutes > _minutes(preferences.daily_end):
            add(
                "DAILY_WINDOW_OVERRUN",
                "warning",
                f"返回终点约 {_format_minutes(end_arrival_minutes)}，"
                f"超过每天结束时间 {preferences.daily_end.strftime('%H:%M')}",
                day=day.date,
            )
        if last_day_with_return and return_place:
            if preferences.return_time is not None:
                return_minutes = _minutes(preferences.return_time)
                if end_arrival_minutes > return_minutes:
                    add(
                        "RETURN_TIME_MISSED",
                        "error",
                        f"最后一天到达返程点「{return_place}」约 "
                        f"{_format_minutes(end_arrival_minutes)}，晚于返程出发时间 "
                        f"{preferences.return_time.strftime('%H:%M')}",
                        day=day.date,
                    )
                else:
                    buffer_minutes = _return_buffer_minutes(return_place)
                    if (
                        end_arrival_minutes
                        > return_minutes - buffer_minutes
                    ):
                        margin = return_minutes - end_arrival_minutes
                        add(
                            "RETURN_TIME_TIGHT",
                            "warning",
                            f"最后一天约 {_format_minutes(end_arrival_minutes)} "
                            f"到达返程点「{return_place}」，距返程出发仅 "
                            f"{margin} 分钟；建议至少预留 {buffer_minutes} 分钟",
                            day=day.date,
                        )

        # Daily walking cap (leg-only data; in-venue walking is not known).
        if preferences.max_daily_walk_m is not None:
            walk_total = 0
            walk_unknown = False
            for leg in day.legs:
                amount = _leg_walk_distance(leg)
                if amount is None:
                    walk_unknown = True
                    continue
                walk_total += amount
            if walk_total > preferences.max_daily_walk_m:
                add(
                    "WALK_LIMIT_EXCEEDED",
                    "warning",
                    f"路段步行合计约 {walk_total} 米，超过当前每日步行目标 "
                    f"{preferences.max_daily_walk_m} 米；请按接受程度决定是否调整",
                    day=day.date,
                )
            add(
                "WALK_LIMIT_NOT_FULLY_VERIFIABLE",
                "warning",
                "每日步行上限只能按路段的接驳步行核对，景区内步行未计入",
                day=day.date,
            )
            if walk_unknown:
                add(
                    "WALK_LIMIT_UNKNOWN",
                    "warning",
                    "部分交通段缺少步行距离，无法完整核对每日步行上限",
                    day=day.date,
                )

        if last_day_with_return:
            if return_place and not _contains(return_place, day.end_anchor):
                add(
                    "RETURN_END_MISMATCH",
                    "error",
                    f"最后一天的终点「{day.end_anchor}」未包含返程点"
                    f"「{return_place}」",
                    day=day.date,
                )
        elif hotel and not _contains(hotel, day.end_anchor):
            add(
                "HOTEL_END_MISMATCH",
                "error",
                f"{day.date.isoformat()} 的终点「{day.end_anchor}」"
                f"未包含酒店「{hotel}」",
                day=day.date,
            )
        same_arrival_hotel = bool(
            hotel and arrival and _same_anchor(hotel, arrival)
        )
        if day_index == 0:
            if arrival and hotel and not same_arrival_hotel:
                if not _contains(arrival, day.start_anchor):
                    add(
                        "FIRST_DAY_ARRIVAL_MISMATCH",
                        "error",
                        f"第1天应从到达点「{arrival}」开始，当前出发锚点是"
                        f"「{day.start_anchor}」",
                        day=day.date,
                    )
                if not items or items[0].kind != "checkin":
                    add(
                        "FIRST_DAY_HOTEL_CHECKIN_MISSING",
                        "error",
                        f"第1天到达「{arrival}」后，第一项应先去酒店「{hotel}」"
                        "放行李/入住（kind=checkin），再安排游览或餐休",
                        day=day.date,
                    )
            elif hotel:
                if not _contains(hotel, day.start_anchor):
                    add(
                        "FIRST_DAY_START_MISMATCH",
                        "error",
                        f"第1天应从酒店「{hotel}」出发（未提供到达点时）；"
                        f"当前出发锚点是「{day.start_anchor}」",
                        day=day.date,
                    )
            elif arrival:
                if not _contains(arrival, day.start_anchor):
                    add(
                        "FIRST_DAY_ARRIVAL_MISMATCH",
                        "error",
                        f"第1天应从出发地「{arrival}」开始，当前出发锚点是"
                        f"「{day.start_anchor}」",
                        day=day.date,
                    )
        elif hotel and not _contains(hotel, day.start_anchor):
            add(
                "HOTEL_START_MISMATCH",
                "error",
                f"第 {day_index + 1} 天应从酒店「{hotel}」出发，"
                f"当前出发锚点是「{day.start_anchor}」",
                day=day.date,
            )

    # Cross-day constraints.
    names = [item.name for day in plan.days for item in day.items]
    for required in preferences.must_visit:
        if not any(_match_any(required, name) for name in names):
            add(
                "MUST_VISIT_MISSING",
                "error",
                f"必去地点「{required}」没有出现在行程中",
            )
    for forbidden in preferences.avoid:
        if any(_match_any(forbidden, name) for name in names):
            add(
                "AVOID_PRESENT",
                "error",
                f"行程包含用户明确避开的「{forbidden}」",
            )
    for preferred in preferences.locked_items:
        if preferred not in new_items and preferred not in old_items:
            add(
                "LOCKED_ITEM_UNKNOWN",
                "error",
                f"锁定活动「{preferred}」在当前/提交行程中都不存在",
            )

    _check_appointments(preferences, plan, add)
    _check_locked_items(preferences, plan, previous, add)
    # previous completed/locked IDs are enforced by _check_locked_items.
    budget_summary = _budget_summary(preferences, plan, add)
    return CheckResult(issues=issues, budget_summary=budget_summary)

from __future__ import annotations

from datetime import date, time

from lite.checks import check_plan
from lite.models import CostRange, TripPlan

from .helpers import make_plan, make_preferences, make_sources, make_stored


def test_valid_plan_passes_basic_checks() -> None:
    preferences = make_preferences()
    plan = make_plan()
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert result.warnings == []
    assert result.budget_summary is not None
    assert result.budget_summary.within_limit is True


def test_overrun_is_a_warning_not_a_deletion_instruction() -> None:
    preferences = make_preferences(daily_end=time(11, 45))
    plan = make_plan()
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert any(issue.code == "DAILY_WINDOW_OVERRUN" for issue in result.warnings)


def test_hotel_end_mismatch_is_an_error() -> None:
    preferences = make_preferences()
    plan = make_plan(end_anchor="北京路")
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(issue.code == "HOTEL_END_MISMATCH" for issue in result.errors)


def test_missing_source_is_an_error() -> None:
    preferences = make_preferences()
    plan = make_plan()
    visit = next(item for item in plan.days[0].items if item.kind == "visit")
    visit.source_ids = ["src-does-not-exist"]
    sources = make_sources("src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(issue.code == "SOURCE_NOT_FOUND" for issue in result.errors)


def _two_day_repeated_item(name: str, kind: str):
    preferences = make_preferences(
        dates=[date(2027, 1, 1), date(2027, 1, 2)]
    )
    first = make_plan(name=name)
    day1 = first.days[0]
    day1.items[1].kind = kind
    day2 = day1.model_copy(deep=True)
    day2.date = date(2027, 1, 2)
    day2.start_anchor = "广州四季酒店"
    mapping = {item.item_id: f"d2-{item.item_id}" for item in day2.items}
    for item in day2.items:
        item.item_id = mapping[item.item_id]
    for leg in day2.legs:
        leg.from_id = mapping.get(leg.from_id, leg.from_id)
        leg.to_id = mapping.get(leg.to_id, leg.to_id)
    plan = TripPlan(
        preference_revision=first.preference_revision,
        days=[day1, day2],
        assumptions=first.assumptions,
    )
    return preferences, plan


def test_repeated_restaurant_across_days_is_an_error() -> None:
    preferences, plan = _two_day_repeated_item("同一家餐厅", "meal")
    sources = make_sources("src-item", "src-leg1", "src-leg2")

    result = check_plan(preferences, plan, sources, today=None)

    assert any(issue.code == "REPEATED_MEAL" for issue in result.errors)


def test_repeated_visit_across_days_is_an_error() -> None:
    preferences, plan = _two_day_repeated_item("北京路步行街", "visit")
    sources = make_sources("src-item", "src-leg1", "src-leg2")

    result = check_plan(preferences, plan, sources, today=None)

    assert any(issue.code == "REPEATED_VISIT" for issue in result.errors)


def test_start_leg_shortfall_is_a_warning() -> None:
    preferences = make_preferences()
    plan = make_plan(first_leg_duration=40)
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert any(issue.code == "START_TIME_SHORTFALL" for issue in result.warnings)


def _two_item_plan(second_start: time):
    plan = make_plan()
    day = plan.days[0]
    first = next(item for item in day.items if item.kind == "visit")
    second = first.model_copy(
        update={
            "item_id": "v2",
            "name": "第二个测试地点",
            "start": second_start,
            "end": time(14, 0),
            "poi_id": "B0v2",
        }
    )
    checkin_leg, end_leg = day.legs[1], day.legs[2]
    bridge = end_leg.model_copy(
        update={"from_id": "v1", "to_id": "v2", "duration_min": 30}
    )
    last = end_leg.model_copy(update={"from_id": "v2", "to_id": "end"})
    day.items.append(second)
    day.legs = [day.legs[0], checkin_leg, bridge, last]
    return plan


def test_minor_inter_item_shortfall_is_a_warning() -> None:
    preferences = make_preferences()
    plan = _two_item_plan(time(12, 30))
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert any(
        issue.code == "TRANSPORT_TIME_SHORTFALL" for issue in result.warnings
    )


def test_large_inter_item_shortfall_is_an_error() -> None:
    preferences = make_preferences()
    plan = _two_item_plan(time(12, 25))
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(
        issue.code == "TRANSPORT_TIME_SHORTFALL" for issue in result.errors
    )


def test_known_lower_cost_over_budget_is_an_error() -> None:
    preferences = make_preferences(
        budget={
            "amount_minor": 100,
            "scope": "party_trip",
            "basis": "whole_trip",
            "covers": ["tickets"],
        }
    )
    plan = make_plan()
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(issue.code == "BUDGET_LIMIT_EXCEEDED" for issue in result.errors)


def test_unknown_ticket_cost_is_a_warning_not_free() -> None:
    preferences = make_preferences()
    plan = make_plan(item_cost=CostRange(lower_minor=None, upper_minor=None))
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(issue.code == "BUDGET_UNKNOWN" for issue in result.warnings)
    assert result.budget_summary is not None
    assert result.budget_summary.within_limit is None


def test_missing_must_visit_is_an_error() -> None:
    preferences = make_preferences(must_visit=["广州塔"])
    plan = make_plan()
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(issue.code == "MUST_VISIT_MISSING" for issue in result.errors)


def test_long_walk_mode_is_a_warning() -> None:
    preferences = make_preferences(transport=["walk", "transit"])
    plan = make_plan(
        first_leg_mode="walk",
        first_leg_distance_m=2000,
        first_leg_walk_m=2000,
        last_leg_mode="walk",
    )
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert any(issue.code == "LONG_WALK" for issue in result.warnings)


def test_daily_walk_target_overrun_is_a_warning() -> None:
    preferences = make_preferences(
        transport=["walk", "transit"], max_daily_walk_m=1000
    )
    plan = make_plan(
        first_leg_mode="walk",
        first_leg_distance_m=2000,
        first_leg_walk_m=2000,
        last_leg_mode="walk",
    )
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert any(issue.code == "WALK_LIMIT_EXCEEDED" for issue in result.warnings)


def test_unconfirmed_reservation_is_a_warning_not_a_blocker() -> None:
    preferences = make_preferences()
    plan = make_plan(reservation_status="required")
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert any(
        issue.code == "RESERVATION_UNCONFIRMED" for issue in result.warnings
    )


def test_completed_item_cannot_be_silently_dropped() -> None:
    preferences = make_preferences()
    old_plan = make_plan(item_id="v1", completed=True)
    previous = make_stored(old_plan)
    new_plan = make_plan(item_id="v2")
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(
        preferences,
        new_plan,
        sources,
        previous_plan=previous,
        today=None,
    )
    assert any(issue.code == "LOCKED_ITEM_MISSING" for issue in result.errors)


def _two_day_plan():
    plan = make_plan()
    second_day = plan.days[0].model_copy(deep=True)
    second_day.date = date(2027, 1, 2)
    second_day.items[1].name = "第二天测试地点"
    second_day.items[1].poi_id = "B0v1d2"
    id_map = {"d1-hotel": "d2-hotel", "v1": "v1d2"}
    for item in second_day.items:
        item.item_id = id_map.get(item.item_id, f"{item.item_id}d2")
    for leg in second_day.legs:
        leg.from_id = id_map.get(leg.from_id, leg.from_id)
        leg.to_id = id_map.get(leg.to_id, leg.to_id)
    second_day.start_anchor = "广州四季酒店"
    second_day.end_anchor = "广州四季酒店"
    plan.days.append(second_day)
    return plan


def test_two_day_plan_starts_and_ends_at_hotel() -> None:
    preferences = make_preferences(
        dates=[date(2027, 1, 1), date(2027, 1, 2)]
    )
    plan = _two_day_plan()
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert result.warnings == []


def test_second_day_must_start_at_hotel() -> None:
    preferences = make_preferences(
        dates=[date(2027, 1, 1), date(2027, 1, 2)]
    )
    plan = _two_day_plan()
    plan.days[1].start_anchor = "广州南站"
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(issue.code == "HOTEL_START_MISMATCH" for issue in result.errors)


def test_first_day_starts_at_arrival_not_hotel() -> None:
    preferences = make_preferences()
    plan = make_plan()
    plan.days[0].start_anchor = "广州四季酒店"
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(
        issue.code == "FIRST_DAY_ARRIVAL_MISMATCH" for issue in result.errors
    )


def test_first_day_requires_hotel_drop_after_arrival() -> None:
    preferences = make_preferences()
    plan = make_plan()
    plan.days[0].items[0].kind = "other"
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(
        issue.code == "FIRST_DAY_HOTEL_CHECKIN_MISSING"
        for issue in result.errors
    )


def test_first_day_item_before_arrival_time_is_an_error() -> None:
    preferences = make_preferences(arrival_time=time(10, 0))
    plan = make_plan()
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(
        issue.code == "BEFORE_ARRIVAL_TIME" for issue in result.errors
    )
    assert any(
        issue.code == "ARRIVAL_TIME_SHORTFALL" for issue in result.errors
    )


def test_arrival_time_shortfall_is_an_error() -> None:
    preferences = make_preferences(arrival_time=time(9, 0))
    plan = make_plan(first_leg_duration=40)
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(
        issue.code == "ARRIVAL_TIME_SHORTFALL" for issue in result.errors
    )


def test_last_day_ends_at_return_place() -> None:
    preferences = make_preferences(
        return_place="广州南站", return_time=time(15, 0)
    )
    plan = make_plan(end_anchor="广州南站")
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert result.warnings == []


def test_return_time_missed_is_an_error() -> None:
    preferences = make_preferences(
        return_place="广州南站", return_time=time(12, 30)
    )
    plan = make_plan(end_anchor="广州南站")
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(issue.code == "RETURN_TIME_MISSED" for issue in result.errors)


def test_return_time_tight_is_a_warning() -> None:
    preferences = make_preferences(
        return_place="广州南站", return_time=time(13, 15)
    )
    plan = make_plan(end_anchor="广州南站")
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert any(
        issue.code == "RETURN_TIME_TIGHT" for issue in result.warnings
    )


def test_return_end_mismatch_is_an_error() -> None:
    preferences = make_preferences(
        return_place="广州南站", return_time=time(15, 0)
    )
    plan = make_plan()
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert any(
        issue.code == "RETURN_END_MISMATCH" for issue in result.errors
    )
    assert not any(
        issue.code == "HOTEL_END_MISMATCH" for issue in result.errors
    )


def test_return_place_falls_back_with_a_warning() -> None:
    preferences = make_preferences(return_time=time(15, 0))
    plan = make_plan(end_anchor="广州南站")
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []
    assert any(
        issue.code == "RETURN_PLACE_ASSUMED" for issue in result.warnings
    )


def test_last_day_of_two_day_plan_returns_from_hotel_to_station() -> None:
    preferences = make_preferences(
        dates=[date(2027, 1, 1), date(2027, 1, 2)],
        return_place="广州南站",
        return_time=time(15, 0),
    )
    plan = _two_day_plan()
    plan.days[1].end_anchor = "广州南站"
    sources = make_sources("src-item", "src-leg1", "src-leg2")
    result = check_plan(preferences, plan, sources, today=None)
    assert result.errors == []

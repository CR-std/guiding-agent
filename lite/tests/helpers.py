from __future__ import annotations

from datetime import date, datetime, time
from typing import Any

from lite.models import (
    SHANGHAI,
    Budget,
    CostRange,
    DayPlan,
    Party,
    PlanItem,
    Preferences,
    SourceRecord,
    StoredPlan,
    TravelLeg,
    TripPlan,
)
from lite.config import LiteConfig
from lite.session import SessionStore


def make_preferences(**updates: Any) -> Preferences:
    data: dict[str, Any] = {
        "city": "广州",
        "dates": [date(2027, 1, 1)],
        "start_place": "广州南站",
        "hotel": "广州四季酒店",
        "party": Party(adults=2),
        "budget": Budget(
            amount_minor=100000,
            scope="party_trip",
            basis="whole_trip",
            covers=["tickets"],
        ),
        "daily_start": time(9, 0),
        "daily_end": time(20, 0),
        "transport": ["walk", "transit"],
    }
    data.update(updates)
    return Preferences.model_validate(data)


def make_sources(*source_ids: str) -> dict[str, SourceRecord]:
    return {
        source_id: SourceRecord(
            source_id=source_id,
            kind="map",
            provider="amap-mcp",
            title=f"fixture {source_id}",
            query="fixture",
            retrieved_at=datetime(2026, 12, 23, tzinfo=SHANGHAI),
        )
        for source_id in source_ids
    }


def make_plan(
    *,
    item_id: str = "v1",
    name: str = "陈家祠",
    end_anchor: str = "广州四季酒店",
    revision: int = 1,
    item_source_ids: list[str] | None = None,
    leg_source_ids: list[str] | None = None,
    item_start: time = time(10, 15),
    item_end: time = time(12, 15),
    first_leg_duration: int = 30,
    last_leg_duration: int = 30,
    first_leg_mode: str = "transit",
    last_leg_mode: str = "transit",
    first_leg_walk_m: int | None = 300,
    first_leg_distance_m: int | None = None,
    item_cost: CostRange | None = None,
    opening_status: str = "known",
    opening_start: time | None = time(9, 0),
    opening_end: time | None = time(17, 0),
    reservation_status: str = "not_required",
    locked: bool = False,
    completed: bool = False,
) -> TripPlan:
    item_source_ids = item_source_ids or ["src-item"]
    leg_source_ids = leg_source_ids or ["src-leg1", "src-leg2"]
    checkin = PlanItem(
        item_id="d1-hotel",
        kind="checkin",
        name="到广州四季酒店放行李",
        start=time(9, 30),
        end=time(9, 45),
        poi_id="B0hotel",
        longitude=113.323,
        latitude=23.117,
        opening_status="known",
        opening_start=time(0, 0),
        opening_end=time(23, 59),
        reservation_status="not_required",
        source_ids=[],
    )
    item = PlanItem(
        item_id=item_id,
        kind="visit",
        name=name,
        start=item_start,
        end=item_end,
        poi_id=f"B0{item_id}",
        longitude=113.25,
        latitude=23.13,
        reason="测试用地点",
        opening_status=opening_status,  # type: ignore[arg-type]
        opening_start=opening_start,
        opening_end=opening_end,
        reservation_status=reservation_status,  # type: ignore[arg-type]
        cost=item_cost
        if item_cost is not None
        else CostRange(
            lower_minor=1000,
            upper_minor=1000,
            basis="per_person",
        ),
        source_ids=item_source_ids,
        locked=locked,
        completed=completed,
    )
    day = DayPlan(
        date=date(2027, 1, 1),
        start_anchor="广州南站",
        end_anchor=end_anchor,
        items=[checkin, item],
        legs=[
            TravelLeg(
                from_id="start",
                to_id="d1-hotel",
                mode=first_leg_mode,  # type: ignore[arg-type]
                duration_min=first_leg_duration,
                walk_m=first_leg_walk_m,
                distance_m=first_leg_distance_m,
                source_ids=[leg_source_ids[0]],
                cost=CostRange(
                    lower_minor=200,
                    upper_minor=800,
                    basis="per_person",
                ),
            ),
            TravelLeg(
                from_id="d1-hotel",
                to_id=item_id,
                mode="transit",
                duration_min=30,
                walk_m=200,
                source_ids=[leg_source_ids[1]],
                cost=CostRange(
                    lower_minor=200,
                    upper_minor=800,
                    basis="per_person",
                ),
            ),
            TravelLeg(
                from_id=item_id,
                to_id="end",
                mode=last_leg_mode,  # type: ignore[arg-type]
                duration_min=last_leg_duration,
                source_ids=[leg_source_ids[1]],
                cost=CostRange(
                    lower_minor=200,
                    upper_minor=800,
                    basis="per_person",
                ),
            ),
        ],
    )
    return TripPlan(
        preference_revision=revision,
        days=[day],
        assumptions=["测试假设"],
    )


def make_stored(plan: TripPlan) -> StoredPlan:
    return StoredPlan(plan=plan, status="checked", revision=plan.preference_revision)


class FakeAmap:
    def __init__(self, responses: dict[str, Any] | None = None) -> None:
        self.responses = responses or {}
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def call_tool(
        self, name: str, arguments: dict[str, Any], *, timeout: float | None = None
    ) -> Any:
        self.calls.append((name, dict(arguments)))
        response = self.responses.get(name, {})
        return response(arguments) if callable(response) else response


class FakeResponse:
    def __init__(self, payload: dict[str, Any], status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = str(payload)

    def json(self) -> dict[str, Any]:
        return self._payload


class FakeWebClient:
    def __init__(self, payload: dict[str, Any]) -> None:
        self.payload = payload
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def post(self, url: str, *, json: dict[str, Any], timeout: float | None = None):
        self.calls.append((url, json))
        return FakeResponse(self.payload)


def make_store(**preferences: Any) -> SessionStore:
    config = LiteConfig(
        model_api_key="test-model-key",
        amap_api_key="test-map-key",
        tavily_api_key="test-search-key",
    )
    store = SessionStore(config)
    store.preferences = make_preferences(**preferences)
    return store

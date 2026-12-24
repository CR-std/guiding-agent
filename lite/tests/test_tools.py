from __future__ import annotations

import json
from datetime import date

from lite.models import TripPlan
from lite.session import SessionStore
from lite.tools import build_tools

from .helpers import FakeAmap, FakeWebClient, make_plan, make_sources, make_store


def _tools(store: SessionStore, amap: FakeAmap, web: FakeWebClient | None = None):
    return {
        tool.name: tool
        for tool in build_tools(store, store.config, amap, web)
    }


def test_update_preferences_changes_only_provided_fields() -> None:
    store = make_store()
    amap = FakeAmap()
    tools = _tools(store, amap)
    old_hotel = store.preferences.hotel
    raw = tools["update_preferences"].invoke({"changes": {"city": "深圳"}})
    result = json.loads(raw)
    assert result["ok"] is True
    assert store.preferences.city == "深圳"
    assert store.preferences.hotel == old_hotel
    assert store.preferences.revision == 2
    assert result["data"]["changed_fields"] == ["city"]


def test_search_and_detail_register_sources_and_remember_place() -> None:
    store = make_store()
    amap = FakeAmap(
        {
            "maps_text_search": {
                "pois": [
                    {
                        "id": "B0TEST1",
                        "name": "陈家祠",
                        "address": "中山七路",
                        "typecode": "110000",
                    }
                ]
            },
            "maps_search_detail": {
                "id": "B0TEST1",
                "name": "陈家祠",
                "location": "113.25,23.13",
                "address": "中山七路",
                "type": "风景名胜",
                "open_time": "09:00-17:00",
            },
        }
    )
    tools = _tools(store, amap)
    search = json.loads(
        tools["search_places"].invoke({"keywords": "陈家祠", "city": "广州"})
    )
    assert search["ok"] is True
    assert search["source_ids"]
    detail = json.loads(
        tools["get_place_detail"].invoke({"poi_id": "B0TEST1"})
    )
    assert detail["ok"] is True
    assert detail["data"]["longitude"] == 113.25
    assert detail["data"]["latitude"] == 23.13
    assert "B0TEST1" in store.place_cache


def test_route_auto_compares_only_default_allowed_modes_and_avoids_long_walk() -> None:
    store = make_store(
        transport=["walk", "transit"]
    )
    store.place_cache = {
        "P1": {"name": "A", "longitude": 113.0, "latitude": 23.0, "source_id": None},
        "P2": {"name": "B", "longitude": 113.1, "latitude": 23.1, "source_id": None},
    }
    amap = FakeAmap(
        {
            "maps_direction_walking": {
                "route": {"paths": [{"distance": 2000, "duration": 1500}]}
            },
            "maps_direction_transit_integrated": {
                "distance": "2100",
                "transits": [
                    {
                        "duration": "1700",
                        "walking_distance": "800",
                        "segments": [
                            {
                                "bus": {
                                    "buslines": [
                                        {
                                            "name": "地铁1号线",
                                            "departure_stop": {"name": "体育西路"},
                                            "arrival_stop": {"name": "公园前"},
                                        }
                                    ]
                                }
                            }
                        ],
                    }
                ],
            },
            "maps_direction_driving": {
                "paths": [{"distance": 2200, "duration": 600}]
            },
        }
    )
    tools = _tools(store, amap)
    raw = tools["plan_route"].invoke(
        {
            "origin": "P1",
            "destination": "P2",
            "city": "广州",
            "mode": "auto",
        }
    )
    result = json.loads(raw)
    assert result["ok"] is True
    assert result["data"]["recommended_mode"] == "transit"
    recommended = result["data"]["recommended"]
    assert "地铁1号线" in recommended["summary"]
    assert "体育西路→公园前" in recommended["summary"]
    assert recommended["rides"][0]["from_stop"] == "体育西路"
    assert recommended["rides"][0]["to_stop"] == "公园前"
    assert [k for k, _ in amap.calls if k == "maps_direction_driving"] == []


def test_route_auto_excludes_pure_bus_for_short_walk() -> None:
    store = make_store(transport=["walk", "transit"])
    store.place_cache = {
        "P1": {"name": "A", "longitude": 113.0, "latitude": 23.0, "source_id": None},
        "P2": {"name": "B", "longitude": 113.01, "latitude": 23.0, "source_id": None},
    }
    amap = FakeAmap(
        {
            "maps_direction_walking": {
                "route": {"paths": [{"distance": 600, "duration": 450}]}
            },
            "maps_direction_transit_integrated": {
                "distance": "900",
                "transits": [
                    {
                        "duration": "1200",
                        "walking_distance": "200",
                        "segments": [
                            {
                                "bus": {
                                    "buslines": [
                                        {
                                            "name": "B1路",
                                            "departure_stop": {"name": "甲站"},
                                            "arrival_stop": {"name": "乙站"},
                                        }
                                    ]
                                }
                            }
                        ],
                    }
                ],
            },
        }
    )
    result = json.loads(
        _tools(store, amap)["plan_route"].invoke(
            {
                "origin": "P1",
                "destination": "P2",
                "city": "广州",
                "mode": "auto",
            }
        )
    )
    assert result["ok"] is True
    assert result["data"]["short_walk_bus_excluded"] is True
    assert result["data"]["recommended_mode"] == "walk"
    assert all(
        option["mode"] != "transit"
        for option in result["data"]["options"]
    )


def test_weather_out_of_forecast_is_explicit() -> None:
    store = make_store()
    amap = FakeAmap(
        {
            "maps_weather": {
                "city": "广州市",
                "forecasts": [
                    {
                        "date": "2026-12-24",
                        "dayweather": "晴",
                        "nightweather": "多云",
                        "daytemp": "23",
                        "nighttemp": "12",
                    }
                ],
            }
        }
    )
    result = json.loads(
        _tools(store, amap)["get_weather"].invoke(
            {"city": "广州", "target_date": "2027-01-20"}
        )
    )
    assert result["ok"] is True
    assert result["data"]["available"] is False
    assert result["data"]["available_dates"] == ["2026-12-24"]


def test_query_tools_work_when_turn_limits_are_unlimited() -> None:
    store = make_store()
    store.start_turn("查找一个测试地点")
    amap = FakeAmap(
        {
            "maps_text_search": {
                "pois": [
                    {
                        "id": "B0TEST1",
                        "name": "陈家祠",
                        "address": "中山七路",
                        "typecode": "110000",
                    }
                ]
            }
        }
    )
    result = json.loads(
        _tools(store, amap)["search_places"].invoke(
            {"keywords": "陈家祠", "city": "广州"}
        )
    )
    assert result["ok"] is True
    assert result["source_ids"]


def test_web_search_registers_sources() -> None:
    store = make_store()
    web = FakeWebClient(
        {
            "results": [
                {
                    "title": "官方开放页面",
                    "url": "https://example.com/official",
                    "content": "开放时间 09:00–17:00",
                }
            ]
        }
    )
    result = json.loads(
        _tools(store, FakeAmap(), web)["search_web"].invoke({"query": "陈家祠 开放时间"})
    )
    assert result["ok"] is True
    assert result["source_ids"]
    assert result["data"][0]["url"] == "https://example.com/official"
    assert store.sources[result["source_ids"][0]].url == "https://example.com/official"


def test_submit_plan_saves_checked_plan() -> None:
    store = make_store()
    store.sources.update(make_sources("src-item", "src-leg1", "src-leg2"))
    plan = make_plan()
    result = json.loads(
        _tools(store, FakeAmap())["submit_plan"].invoke(
            {"plan": plan.model_dump(mode="json")}
        )
    )
    assert result["ok"] is True
    assert result["data"]["saved"] is True
    assert store.plan is not None
    assert store.plan.status == "checked"


def _four_day_chunk(indices: list[int]) -> TripPlan:
    days = []
    for index in indices:
        day = make_plan().days[0].model_copy(deep=True)
        day.date = date(2027, 1, 20 + index)
        mapping = {}
        for item in day.items:
            new_id = f"d{index}-{item.item_id}"
            mapping[item.item_id] = new_id
            item.item_id = new_id
        for leg in day.legs:
            leg.from_id = mapping.get(leg.from_id, leg.from_id)
            leg.to_id = mapping.get(leg.to_id, leg.to_id)
        for item in day.items:
            if item.kind == "visit":
                item.name = f"测试景点{index}"
                item.poi_id = f"B0v1day{index}"
        day.start_anchor = "广州南站" if index == 1 else "广州四季酒店"
        day.end_anchor = "广州四季酒店"
        days.append(day)
    return TripPlan(preference_revision=1, days=days)


def test_chunked_submission_merges_four_day_plan() -> None:
    store = make_store(
        dates=[
            date(2027, 1, 21),
            date(2027, 1, 22),
            date(2027, 1, 23),
            date(2027, 1, 24),
        ]
    )
    store.sources.update(make_sources("src-item", "src-leg1", "src-leg2"))
    tools = _tools(store, FakeAmap())

    first = json.loads(
        tools["submit_plan"].invoke(
            {"plan": _four_day_chunk([1, 2]).model_dump(mode="json")}
        )
    )
    assert first["ok"] is True
    assert first["data"]["partial"] is True
    assert first["data"]["missing_dates"] == ["2027-01-23", "2027-01-24"]
    assert store.plan is None
    assert store.plan_draft is not None

    second = json.loads(
        tools["submit_plan"].invoke(
            {"plan": _four_day_chunk([3, 4]).model_dump(mode="json")}
        )
    )
    assert second["ok"] is True
    assert second["data"]["partial"] is False
    assert store.plan is not None
    assert store.plan_draft is None
    assert [day.date for day in store.plan.plan.days] == [
        date(2027, 1, 21),
        date(2027, 1, 22),
        date(2027, 1, 23),
        date(2027, 1, 24),
    ]


def test_chunked_submission_rejects_four_day_single_batch() -> None:
    store = make_store(
        dates=[
            date(2027, 1, 21),
            date(2027, 1, 22),
            date(2027, 1, 23),
            date(2027, 1, 24),
        ]
    )
    result = json.loads(
        _tools(store, FakeAmap())["submit_plan"].invoke(
            {"plan": _four_day_chunk([1, 2, 3, 4]).model_dump(mode="json")}
        )
    )
    assert result["ok"] is False
    assert result["data"]["errors"][0]["code"] == "PLAN_BATCH_TOO_LARGE"
    assert store.plan is None
    assert store.plan_draft is None


def test_preferences_change_invalidates_plan_draft() -> None:
    store = make_store(
        dates=[
            date(2027, 1, 21),
            date(2027, 1, 22),
            date(2027, 1, 23),
            date(2027, 1, 24),
        ]
    )
    store.sources.update(make_sources("src-item", "src-leg1", "src-leg2"))
    tools = _tools(store, FakeAmap())
    tools["submit_plan"].invoke(
        {"plan": _four_day_chunk([1, 2]).model_dump(mode="json")}
    )
    assert store.plan_draft is not None
    tools["update_preferences"].invoke(
        {"changes": {"notes": "改为不同的安排"}}
    )
    assert store.plan_draft is None

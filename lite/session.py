"""Per-conversation state. No database, globals, or cross-session caches."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage

from .config import LiteConfig
from .models import (
    SHANGHAI,
    Preferences,
    PreferencesPatch,
    SourceRecord,
    StoredPlan,
    TripPlan,
    combine_issues,
    CheckResult,
)


class RunLimitError(RuntimeError):
    """Raised when a per-turn time or external-call guard is exhausted."""


@dataclass
class RunGuard:
    max_seconds: float | None = None
    max_external_calls: int | None = None
    started_at: float = field(default_factory=time.monotonic)
    external_calls: int = 0

    @property
    def deadline(self) -> float | None:
        if self.max_seconds is None:
            return None
        return self.started_at + self.max_seconds

    def remaining_seconds(self) -> float | None:
        if self.deadline is None:
            return None
        return self.deadline - time.monotonic()

    def check_time(self) -> None:
        remaining = self.remaining_seconds()
        if remaining is not None and remaining <= 0:
            raise RunLimitError(
                f"本次回复已超过 {self.max_seconds:.0f} 秒上限，先保留已查到的信息"
            )

    def take_external_call(self) -> None:
        self.check_time()
        if (
            self.max_external_calls is not None
            and self.external_calls >= self.max_external_calls
        ):
            raise RunLimitError(
                f"本次回复的外部工具调用已达到 {self.max_external_calls} 次上限"
            )
        self.external_calls += 1


@dataclass
class SessionStore:
    config: LiteConfig
    preferences: Preferences = field(default_factory=Preferences)
    sources: dict[str, SourceRecord] = field(default_factory=dict)
    plan: StoredPlan | None = None
    plan_draft: TripPlan | None = None
    messages: list[BaseMessage] = field(default_factory=list)
    tool_logs: list[dict[str, Any]] = field(default_factory=list)
    turn_tool_logs: list[dict[str, Any]] = field(default_factory=list)
    preference_updates: list[dict[str, Any]] = field(default_factory=list)
    place_cache: dict[str, dict[str, Any]] = field(default_factory=dict)
    last_user_message: str = ""
    last_error_detail: str | None = None
    last_rejected_errors: list[dict[str, Any]] = field(default_factory=list)
    source_counter: int = 0
    turn: RunGuard | None = None
    turn_previous_plan: StoredPlan | None = None
    max_history_turns: int = 6

    # ------------------------------------------------------------- sources
    def new_source(
        self,
        *,
        kind: str,
        provider: str,
        title: str,
        url: str | None = None,
        query: str | None = None,
        provider_record_id: str | None = None,
        excerpt: str | None = None,
    ) -> SourceRecord:
        self.source_counter += 1
        record = SourceRecord(
            source_id=f"src-{self.source_counter:03d}",
            kind=kind,  # type: ignore[arg-type]
            provider=provider,
            title=title[:300],
            url=url,
            query=query,
            provider_record_id=provider_record_id,
            retrieved_at=datetime.now(SHANGHAI),
            excerpt=(excerpt or "")[:600] or None,
        )
        self.sources[record.source_id] = record
        return record

    def source_id_list(self, records: list[SourceRecord]) -> list[str]:
        return [r.source_id for r in records]

    def remember_place(
        self,
        *,
        poi_id: str | None,
        name: str | None,
        longitude: float | None,
        latitude: float | None,
        source_id: str | None = None,
    ) -> None:
        if not poi_id or longitude is None or latitude is None:
            return
        self.place_cache[poi_id] = {
            "name": name or poi_id,
            "longitude": longitude,
            "latitude": latitude,
            "source_id": source_id,
        }

    # --------------------------------------------------------- preferences
    def apply_preferences(self, patch: PreferencesPatch) -> Preferences:
        fields = patch.model_fields_set
        if not fields:
            return self.preferences
        updates = patch.model_dump(exclude_unset=True, mode="python")
        before = self.preferences.model_dump(exclude={"revision"})
        data = self.preferences.model_dump(mode="python")
        data.update(updates)
        data["revision"] = self.preferences.revision + 1
        candidate = Preferences.model_validate(data)
        if candidate.model_dump(exclude={"revision"}) == before:
            return self.preferences
        self.preferences = candidate
        self.plan_draft = None
        self.preference_updates.append(
            {
                "at": datetime.now(SHANGHAI).isoformat(),
                "revision": candidate.revision,
                "fields": sorted(fields),
                "user_message": self.last_user_message,
            }
        )
        return candidate

    # ------------------------------------------------------------- messages
    def start_turn(self, user_text: str) -> None:
        self.last_user_message = user_text
        self.last_error_detail = None
        self.last_rejected_errors = []
        self.turn_previous_plan = self.plan
        self.turn = RunGuard(
            max_seconds=self.config.max_seconds,
            max_external_calls=self.config.max_external_calls,
        )
        self.turn_tool_logs = []
        self.messages.append(HumanMessage(content=user_text))

    def end_turn(self, messages: list[BaseMessage]) -> None:
        self.messages = self._without_system(messages)
        self._trim_history()
        self.turn = None

    def _without_system(self, messages: list[BaseMessage]) -> list[BaseMessage]:
        # create_agent injects its system prompt internally; storing another
        # SystemMessage next turn would duplicate it.
        return [message for message in messages if message.type != "system"]

    def _trim_history(self) -> None:
        """Keep recent turns while never separating a tool call from its result."""

        if not self.messages:
            return
        human_indexes = [
            index
            for index, message in enumerate(self.messages)
            if isinstance(message, HumanMessage)
        ]
        if len(human_indexes) <= self.max_history_turns:
            return
        keep_from = human_indexes[-self.max_history_turns]
        self.messages = self.messages[keep_from:]

    def store_plan(self, result: CheckResult, plan) -> StoredPlan:
        issues = combine_issues(plan, result)
        status = "needs_verification" if any(
            issue.severity == "warning" for issue in issues
        ) else "checked"
        stored = StoredPlan(
            plan=plan,
            status=status,
            issues=issues,
            budget_summary=result.budget_summary,
            revision=self.preferences.revision,
        )
        self.plan = stored
        self.plan_draft = None
        return stored

    def reset(self) -> None:
        self.preferences = Preferences()
        self.sources.clear()
        self.plan = None
        self.plan_draft = None
        self.messages.clear()
        self.tool_logs.clear()
        self.turn_tool_logs.clear()
        self.preference_updates.clear()
        self.place_cache.clear()
        self.last_user_message = ""
        self.last_error_detail = None
        self.last_rejected_errors.clear()
        self.source_counter = 0
        self.turn = None

    def build_turn_context(self) -> dict[str, Any]:
        return {
            "preferences": self.preferences,
            "sources": self.sources,
        }

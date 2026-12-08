"""Entità evento: scattano quando compare una novità (voto, compito, evento, documento)."""

from __future__ import annotations

from datetime import date
from typing import Any

from homeassistant.components.event import EventEntity
from homeassistant.core import callback

from .entity import NuvolaEntity, NuvolaFamilyEntity

STUDENT_EVENT_TYPES = ["nuovo_voto", "nuovo_compito", "nuovo_evento"]
FAMILY_EVENT_TYPES = ["nuovo_documento"]


def _vote_text(vote: dict[str, Any]) -> str:
    return f"{vote.get('materia') or 'Voto'}: {vote.get('valutazione')}"


_WEEKDAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]


def _homework_text(item: dict[str, Any]) -> str:
    """Es. "Compiti di Inglese per venerdì 04/12"."""
    subject = item.get("materia") or "una materia"
    try:
        due = date.fromisoformat(str(item.get("data")))
    except ValueError:
        return f"Compiti di {subject}"
    return f"Compiti di {subject} per {_WEEKDAYS[due.weekday()]} {due:%d/%m}"


def _event_text(item: dict[str, Any]) -> str:
    return str(item.get("nome") or item.get("titolo") or "Nuovo evento")


class _NewsMixin:
    """Spara un evento per ogni novità, una sola volta per ogni aggiornamento riuscito."""

    _last_update: Any = None

    def _fire_news(self, items: list[tuple[str, dict[str, Any]]]) -> None:
        for event_type, attributes in items:
            self._trigger_event(event_type, attributes)  # type: ignore[attr-defined]
        self.async_write_ha_state()  # type: ignore[attr-defined]


class NuvolaNewsEvent(_NewsMixin, NuvolaEntity, EventEntity):
    _attr_name = "Novità"
    _attr_icon = "mdi:bell-ring"
    _attr_event_types = STUDENT_EVENT_TYPES

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "news")
        self._last_update = (coordinator.data or {}).get("last_update")

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data or {}
        stamp = data.get("last_update")
        # Un aggiornamento fallito lascia gli stessi dati: niente doppioni.
        if stamp is not None and stamp == self._last_update:
            return
        self._last_update = stamp
        news = data.get("news") or {}
        items: list[tuple[str, dict[str, Any]]] = []
        items += [
            ("nuovo_voto", {**vote, "testo": _vote_text(vote)}) for vote in news.get("votes", [])
        ]
        items += [
            ("nuovo_compito", {**item, "testo": _homework_text(item)})
            for item in news.get("homework", [])
        ]
        items += [
            ("nuovo_evento", {**item, "testo": _event_text(item)})
            for item in news.get("events", [])
        ]
        if items:
            self._fire_news(items)
        else:
            self.async_write_ha_state()


class NuvolaFamilyNewsEvent(_NewsMixin, NuvolaFamilyEntity, EventEntity):
    _attr_name = "Novità bacheche"
    _attr_icon = "mdi:bell-ring"
    _attr_event_types = FAMILY_EVENT_TYPES

    def __init__(self, coordinator, entry_id: str) -> None:
        super().__init__(coordinator, entry_id, "news")
        self._last_update = (coordinator.data or {}).get("last_update")

    @callback
    def _handle_coordinator_update(self) -> None:
        data = self.coordinator.data or {}
        stamp = data.get("last_update")
        if stamp is not None and stamp == self._last_update:
            return
        self._last_update = stamp
        documents = (data.get("news") or {}).get("documents", [])
        if documents:
            self._fire_news(
                [
                    (
                        "nuovo_documento",
                        {**doc, "testo": str(doc.get("titolo") or "Nuovo documento")},
                    )
                    for doc in documents
                ]
            )
        else:
            self.async_write_ha_state()


async def async_setup_entry(hass, entry, async_add_entities):
    runtime = entry.runtime_data
    async_add_entities(
        NuvolaNewsEvent(coordinator) for coordinator in runtime.coordinators.values()
    )

    family = runtime.family
    if family is None:
        return
    added = False

    @callback
    def _check() -> None:
        nonlocal added
        if added or not family.data or not family.data.get("boards"):
            return
        added = True
        async_add_entities([NuvolaFamilyNewsEvent(family, entry.entry_id)])

    _check()
    entry.async_on_unload(family.async_add_listener(_check))

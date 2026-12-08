"""Base comune delle entità: un dispositivo per ogni studente."""

from __future__ import annotations

from typing import Any

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import NuvolaCoordinator, NuvolaFamilyCoordinator, student_name

_SCHOOL_KEY_HINTS = ("scuola", "plesso", "istituto")
_NAME_KEYS = ("nome", "descrizione", "denominazione", "nomeCompleto", "label")


def _text_of(value: Any, depth: int = 0) -> str | None:
    """Return a readable name from a string / dict / list value."""
    if isinstance(value, str):
        value = value.strip()
        return value or None
    if depth > 2:
        return None
    if isinstance(value, dict):
        for key in _NAME_KEYS:
            text = _text_of(value.get(key), depth + 1)
            if text:
                return text
    if isinstance(value, list):
        for item in value:
            text = _text_of(item, depth + 1)
            if text:
                return text
    return None


def _school_name(student: dict[str, Any]) -> str | None:
    """Find the school name, wherever the API puts it."""
    # exact key first, then any key that looks like school/plesso/istituto
    text = _text_of(student.get("scuola"))
    if text:
        return text
    for key, value in student.items():
        if any(hint in str(key).lower() for hint in _SCHOOL_KEY_HINTS):
            text = _text_of(value)
            if text:
                return text
    # one level deeper (e.g. classe: {"scuola": {...}})
    for value in student.values():
        if isinstance(value, dict):
            for key, inner in value.items():
                if any(hint in str(key).lower() for hint in _SCHOOL_KEY_HINTS):
                    text = _text_of(inner)
                    if text:
                        return text
    return None


def device_info(coordinator: NuvolaCoordinator) -> DeviceInfo:
    student = coordinator.data["student"]
    details = [
        f"Classe {text}" if (text := _text_of(student.get("classe"))) else None,
        _school_name(student),
    ]
    return DeviceInfo(
        identifiers={(DOMAIN, str(coordinator.student_id))},
        name=f"Nuvola - {student_name(student)}",
        manufacturer="Madisoft",
        model=" · ".join(part for part in details if part) or "Registro elettronico",
    )


class NuvolaEntity(CoordinatorEntity[NuvolaCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: NuvolaCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.student_id}_{key}"
        self._attr_device_info = device_info(coordinator)


def family_device_info(entry_id: str) -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, f"family_{entry_id}")},
        name="Nuvola - Famiglia",
        manufacturer="Madisoft",
        model="Bacheche e comunicazioni dell'account",
    )


class NuvolaFamilyEntity(CoordinatorEntity[NuvolaFamilyCoordinator]):
    """Entità dell'account, non di un singolo figlio."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: NuvolaFamilyCoordinator, entry_id: str, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry_id}_family_{key}"
        self._attr_device_info = family_device_info(entry_id)

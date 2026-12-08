"""Memoria di ciò che è già stato visto, per segnalare solo le novità.

Nuvola non dice "questo è nuovo": lo si capisce confrontando con quello visto prima. Il
confronto sopravvive ai riavvii (salvato su disco), e il primo aggiornamento serve solo da
riferimento, così dopo l'installazione non parte una raffica di notifiche per cose già note.
"""

from __future__ import annotations

from collections import Counter

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

STORAGE_VERSION = 1


class NewsTracker:
    """Ricorda gli elementi già visti, per ambito (un figlio, la famiglia) e per tipo."""

    def __init__(self, hass: HomeAssistant, entry_id: str) -> None:
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}.seen")
        self._seen: dict[str, dict[str, int]] = {}
        self._dirty = False

    async def async_load(self) -> None:
        data = await self._store.async_load()
        self._seen = data if isinstance(data, dict) else {}
        self._dirty = False

    async def async_save(self) -> None:
        if self._dirty:
            self._dirty = False
            await self._store.async_save(self._seen)

    async def async_remove(self) -> None:
        await self._store.async_remove()

    def new(
        self, scope: str, kind: str, keys: list[str], prune_before: str | None = None
    ) -> list[int]:
        """Posizioni degli elementi mai visti prima.

        `keys` identifica ogni elemento. Se due elementi hanno la stessa chiave (due voti uguali
        nello stesso giorno) si contano: ne compare uno in più, è nuovo. Il primo confronto per
        un ambito non segnala nulla: fa solo da riferimento. Gli elementi spariti restano
        "visti": se Nuvola ne perde uno per un errore e poi lo restituisce, non è una novità.
        """
        name = f"{scope}:{kind}"
        current = Counter(keys)
        seen = self._seen.get(name)
        if seen is None:
            self._seen[name] = dict(current)
            self._dirty = True
            return []

        fresh: list[int] = []
        counted: Counter[str] = Counter()
        for index, key in enumerate(keys):
            counted[key] += 1
            if counted[key] > seen.get(key, 0):
                fresh.append(index)

        merged = dict(seen)
        for key, count in current.items():
            merged[key] = max(merged.get(key, 0), count)
        if prune_before is not None:
            merged = {key: count for key, count in merged.items() if key[:10] >= prune_before}
        if merged != seen:
            self._seen[name] = merged
            self._dirty = True
        return fresh

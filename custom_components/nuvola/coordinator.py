from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
import unicodedata
from statistics import mean
from typing import Any

from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
)
from homeassistant.util import dt as dt_util

from .api import NuvolaApi, NuvolaApiError, NuvolaAuthError, NuvolaInvalidCredentials, NuvolaPermissionError
from .const import BOARD_FETCH_CAP, BOARD_PAGE_SIZE, LESSON_DAYS, MAX_RANGE_DAYS, UPDATE_INTERVAL_MINUTES
from .novita import NewsTracker


_LOGGER = logging.getLogger(__name__)


def _num(value: Any) -> float | None:
    if value is None:
        return None

    text = str(value).strip().replace(",", ".")
    text = text.replace("½", ".5")

    try:
        return float(text)
    except ValueError:
        return None


def _date(value: Any) -> date | None:
    if not value:
        return None

    text = str(value)[:10]
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue

    return None


def _normalise_name(value: Any) -> str:
    """Normalise a name for comparison, ignoring case, accents and spaces."""
    if not value:
        return ""

    text = unicodedata.normalize("NFKD", str(value)).casefold()
    return "".join(character for character in text if character.isalnum())


def _student_full_name(student: dict[str, Any]) -> str:
    full_name = student.get("nomeCompleto")
    if full_name:
        return _normalise_name(full_name)

    first_name = student.get("nome") or student.get("nomeAlunno") or ""
    last_name = student.get("cognome") or student.get("cognomeAlunno") or ""
    return _normalise_name(f"{first_name} {last_name}")


def _payment_belongs_to_student(
    payment: dict[str, Any],
    student: dict[str, Any],
) -> bool:
    """Return whether a payment explicitly belongs to this student."""
    student_name = _student_full_name(student)
    if not student_name:
        return False

    payment_first_name = payment.get("nomeAlunno") or payment.get("nome")
    payment_last_name = payment.get("cognomeAlunno") or payment.get("cognome")

    if payment_first_name or payment_last_name:
        payment_name = _normalise_name(
            f"{payment_first_name or ''} {payment_last_name or ''}"
        )
    else:
        payment_name = _normalise_name(
            payment.get("nomeCompleto")
            or payment.get("alunno")
            or payment.get("destinatario")
        )

    # Exclude payments without a recognisable student name. Assigning them
    # could mix one student's payments into another student's sensor.
    return bool(payment_name and payment_name == student_name)


def _text(value: Any) -> str:
    """Testo di un campo che può essere stringa o lista di stringhe."""
    if value is None:
        return ""
    if isinstance(value, list):
        return "\n".join(str(part).strip() for part in value if str(part).strip())
    return str(value).strip()


def homework_entry(item: dict[str, Any], day: date) -> dict[str, Any]:
    """Compito nel formato esposto dalle entità."""
    assigned = _date(item.get("dataAssegnazione"))
    attachments = item.get("allegati")
    return {
        "data": day.isoformat(),
        "materia": item.get("materia") or item.get("nomeMateria"),
        "descrizione": _text(item.get("descrizioneCompito") or item.get("descrizione")),
        "docente": item.get("docente"),
        "assegnato_il": assigned.isoformat() if assigned else None,
        "allegati": len(attachments) if isinstance(attachments, list) else 0,
    }


def date_chunks(start: date, end: date, size: int = MAX_RANGE_DAYS):
    """Intervalli di al massimo `size` giorni: Nuvola rifiuta quelli più lunghi."""
    while start <= end:
        stop = min(start + timedelta(days=size - 1), end)
        yield start, stop
        start = stop + timedelta(days=1)


def lesson_entries(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Argomenti: Nuvola li raggruppa per ora di lezione, con il giorno in ogni ora."""
    entries: list[dict[str, Any]] = []
    for block in blocks:
        for hour in block.get("ore") or []:
            day = _date(hour.get("giorno")) if isinstance(hour, dict) else None
            if day is None:
                continue
            for topic in hour.get("argomenti") or []:
                if not isinstance(topic, dict):
                    continue
                attachments = topic.get("allegati")
                videos = topic.get("video_youtube")
                entries.append(
                    {
                        "data": day.isoformat(),
                        "ora": hour.get("numeroOra"),
                        "dalle": hour.get("inizioOra"),
                        "alle": hour.get("fineOra"),
                        "materia": topic.get("materia"),
                        "docente": topic.get("docente"),
                        "tipo": topic.get("tipo"),
                        "argomento": _text(topic.get("nomeArgomento")),
                        "descrizione": _text(topic.get("descrizioneEstesa")),
                        "note": _text(topic.get("annotazioni")),
                        "allegati": len(attachments) if isinstance(attachments, list) else 0,
                        "video": len(videos) if isinstance(videos, list) else 0,
                    }
                )
    return entries


def _lesson_key(entry: dict[str, Any]) -> tuple:
    return (
        entry["data"],
        entry["materia"],
        entry["argomento"],
        entry["descrizione"],
        entry["docente"],
        entry["tipo"],
    )


def summarize_lessons(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Unisce le ore consecutive con la stessa materia e lo stesso argomento."""
    groups: list[dict[str, Any]] = []
    for entry in entries:
        last = groups[-1] if groups else None
        hour = entry["ora"]
        if (
            last is not None
            and hour is not None
            and last["last"] is not None
            and last["key"] == _lesson_key(entry)
            and hour in (last["last"], last["last"] + 1)
        ):
            if hour != last["last"]:
                last["last"] = hour
                last["entry"]["alle"] = entry["alle"]
            continue
        groups.append(
            {"key": _lesson_key(entry), "first": hour, "last": hour, "entry": dict(entry)}
        )

    summary = []
    for group in groups:
        first, last = group["first"], group["last"]
        item = group["entry"]
        item.pop("ora")
        item["ore"] = (
            None if first is None else f"{first}ª" if first == last else f"{first}ª-{last}ª"
        )
        summary.append(item)
    return summary


def vote_entry(vote: dict[str, Any]) -> dict[str, Any]:
    """Voto nel formato esposto dalle entità."""
    return {
        "data": vote.get("data"),
        "materia": vote.get("nomeMateria") or vote.get("materia"),
        "valutazione": vote.get("valutazione", vote.get("valore")),
        "tipo": vote.get("tipologia") or vote.get("tipo"),
        "docente": vote.get("docente"),
        "descrizione": vote.get("descrizione"),
    }


def _iso(value: Any) -> str | None:
    day = _date(value)
    return day.isoformat() if day else None


def document_entry(item: dict[str, Any], board_name: Any, board_id: int) -> dict[str, Any]:
    """Documento di bacheca; `letto` è None se Nuvola non lo dice."""
    meta = item.get("metadata")
    return {
        "id": item.get("id"),
        "bacheca_id": board_id,
        "bacheca": board_name,
        "titolo": _text(item.get("oggetto")),
        "categoria": item.get("nomeVoceTitolario"),
        "numero": item.get("numeroRegistro"),
        "data_numero": _iso(item.get("dataNumeroRegistro")),
        "pubblicato_il": _iso(item.get("dataPubblicazione")),
        "archiviato_il": _iso(item.get("dataArchiviazione")),
        "letto": meta.get("isRead") if isinstance(meta, dict) else None,
        "adesione_richiesta": bool(item.get("adesioneRichiesta")),
        "scadenza_adesione": _iso(item.get("dataScadenzaAdesione")),
    }


def _vote_key(vote: dict[str, Any]) -> str:
    """Impronta di un voto: Nuvola non dà un identificativo.

    La descrizione non c'è di proposito: se il docente la corregge non è un voto nuovo.
    Due voti uguali nello stesso giorno restano distinti perché si contano.
    """
    parts = (
        _iso(vote.get("data")),
        vote.get("nomeMateria") or vote.get("materia"),
        vote.get("valutazione", vote.get("valore")),
        vote.get("tipologia") or vote.get("tipo"),
    )
    return "|".join(str(part or "") for part in parts)


def _homework_key(entry: dict[str, Any]) -> str:
    """Data di consegna, materia e assegnazione: una modifica del testo non è una novità."""
    return f"{entry['data']}|{entry['materia']}|{entry['assegnato_il']}"


def _event_key(event: dict[str, Any]) -> str:
    return str(event.get("id") or f"{event.get('nome')}|{event.get('dataInizio')}")


def student_name(student: dict[str, Any]) -> str:
    return str(
        student.get("nomeCompleto")
        or f"{student.get('nome', '')} {student.get('cognome', '')}".strip()
        or f"Studente {student.get('id', '')}"
    )


class NuvolaCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    def __init__(self, hass, api: NuvolaApi, student_id: int, homework_days: int, tracker: NewsTracker) -> None:
        self.api = api
        self.student_id = student_id
        self.homework_days = homework_days
        self.tracker = tracker

        super().__init__(
            hass,
            _LOGGER,
            name="Nuvola Madisoft",
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )

    def _detect_news(
        self,
        votes: list[dict[str, Any]] | None,
        homework: list[dict[str, Any]],
        events: list[dict[str, Any]],
        today: date,
    ) -> dict[str, list[dict[str, Any]]]:
        """Voti, compiti ed eventi comparsi dall'ultimo aggiornamento."""
        news: dict[str, list[dict[str, Any]]] = {"votes": [], "homework": [], "events": []}
        tracker = self.tracker
        if tracker is None:
            return news
        scope = f"s{self.student_id}"
        if votes is not None:
            news["votes"] = [
                vote_entry(votes[i])
                for i in tracker.new(scope, "votes", [_vote_key(v) for v in votes])
            ]
        # Con un orizzonte diverso cambiano i compiti visibili: nuovo riferimento, nessuna novità.
        news["homework"] = [
            homework[i]
            for i in tracker.new(
                scope,
                f"homework{self.homework_days}",
                [_homework_key(h) for h in homework],
                prune_before=(today - timedelta(days=60)).isoformat(),
            )
        ]
        news["events"] = [
            events[i] for i in tracker.new(scope, "events", [_event_key(e) for e in events])
        ]
        return news

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            students = await self.api.get_students()
            student = next(
                (
                    item
                    for item in students
                    if int(item.get("id", -1)) == self.student_id
                ),
                None,
            )
            if not student:
                raise UpdateFailed(
                    "Studente non trovato nell'account Nuvola."
                )

            periods = await self.api.get_periods(self.student_id)
            current_period = next(
                (item for item in periods if item.get("corrente") is True),
                periods[-1] if periods else None,
            )

            absences = await self.api.get_absences(self.student_id)
            notes = await self.api.get_notes(self.student_id)
            notifications = await self.api.get_notification_count(
                self.student_id
            )

            subjects: list[dict[str, Any]] = []
            votes_available = False
            if current_period and current_period.get("id") is not None:
                try:
                    subjects = await self.api.get_subject_votes(
                        self.student_id,
                        int(current_period["id"]),
                    )
                    votes_available = True
                except NuvolaPermissionError as err:
                    _LOGGER.warning(
                        "Accesso ai voti negato: %s",
                        err,
                    )

            homework: list[dict[str, Any]] = []
            today = dt_util.now().date()

            for start, end in date_chunks(today, today + timedelta(days=self.homework_days - 1)):
                try:
                    items = await self.api.get_homework_range(self.student_id, start, end)
                except NuvolaApiError as err:
                    _LOGGER.warning("Compiti non disponibili dal %s al %s: %s", start, end, err)
                    continue
                for item in items:
                    day = _date(item.get("dataConsegna"))
                    if day is not None and start <= day <= end:
                        homework.append({
                            **item, "_date": day.isoformat(),
                            "materia": item.get("materia") or item.get("nomeMateria"),
                            "descrizione": item.get("descrizioneCompito") or item.get("descrizione"),
                        })
            homework.sort(key=lambda item: item["_date"])

            lessons = []
            try:
                blocks = await self.api.get_lessons_range(
                    self.student_id, today - timedelta(days=LESSON_DAYS - 1), today
                )
            except NuvolaApiError as err:
                _LOGGER.debug("Lezioni non disponibili: %s", err)
            else:
                lessons = lesson_entries(blocks)
                lessons.sort(key=lambda item: (item["data"], -(item["ora"] or 0)), reverse=True)

            events: list[dict[str, Any]] = []
            for endpoint in (
                "eventi-classe",
                "eventi-classe-materia",
                "eventi-alunno",
            ):
                try:
                    events.extend(
                        await self.api.get_events(
                            self.student_id,
                            endpoint,
                        )
                    )
                except NuvolaApiError:
                    pass

            payments: list[dict[str, Any]] = []
            try:
                all_payments = await self.api.get_payments(self.student_id)
                payments = [
                    payment
                    for payment in all_payments
                    if _payment_belongs_to_student(payment, student)
                ]
            except NuvolaApiError:
                pass

            # The documented period/subject endpoint includes the individual
            # votes. A successful empty list means zero votes; a 403 means
            # the vote data is unknown, not zero.
            visible_votes: list[dict[str, Any]] = []
            for subject in subjects:
                subject_votes = subject.get("voti", [])
                if not isinstance(subject_votes, list):
                    continue
                for vote in subject_votes:
                    if not isinstance(vote, dict) or vote.get("visibile", True) is False:
                        continue
                    item = dict(vote)
                    item.setdefault("materia", subject.get("materia"))
                    visible_votes.append(item)

            numeric_votes = [
                number
                for number in (
                    _num(vote.get("valore", vote.get("valutazione")))
                    for vote in visible_votes
                )
                if number is not None and 0 <= number <= 10
            ]

            averages = []
            for subject in subjects:
                number = _num(subject.get("media"))
                if number is not None:
                    averages.append(number)

            last_vote = None
            dated_votes = []
            for vote in visible_votes:
                vote_date = _date(vote.get("data"))
                if vote_date:
                    dated_votes.append((vote_date, vote))

            if dated_votes:
                dated_votes.sort(key=lambda item: item[0], reverse=True)
                last_vote = dated_votes[0][1]

            absence_count = sum(
                1
                for item in absences
                if str(item.get("tipo", "")).lower() == "assenza"
            )
            late_count = sum(
                1
                for item in absences
                if str(item.get("tipo", "")).lower() == "ritardo"
            )
            exit_count = sum(
                1
                for item in absences
                if str(item.get("tipo", "")).lower() == "uscita"
            )
            unjustified_count = sum(
                1
                for item in absences
                if item.get("giustificata") is False
            )

            news = self._detect_news(
                visible_votes if votes_available else None,
                [homework_entry(item, date.fromisoformat(item["_date"])) for item in homework],
                events,
                today,
            )
            await self.tracker.async_save()
            return {
                "student": student,
                "periods": periods,
                "current_period": current_period,
                "votes": visible_votes,
                "votes_available": votes_available,
                "subjects": subjects,
                "absences": absences,
                "notes": notes,
                "notifications": notifications,
                "homework": homework,
                "lessons": lessons,
                "lessons_summary": summarize_lessons(lessons),
                "news": news,
                "last_update": dt_util.utcnow(),
                "events": events,
                "payments": payments,
                "stats": {
                    "average_votes": (
                        round(mean(numeric_votes), 2)
                        if numeric_votes
                        else None
                    ),
                    "average_subjects": (
                        round(mean(averages), 2)
                        if averages
                        else None
                    ),
                    "absence_count": absence_count,
                    "late_count": late_count,
                    "exit_count": exit_count,
                    "unjustified_count": unjustified_count,
                },
                "last_vote": last_vote,
                "last_update": dt_util.now().isoformat(),
            }

        except NuvolaInvalidCredentials as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (NuvolaAuthError, NuvolaApiError) as err:
            raise UpdateFailed(str(err)) from err
        except Exception as err:
            _LOGGER.exception("Errore inatteso aggiornando Nuvola")
            raise UpdateFailed(f"Errore inatteso: {err}") from err

class NuvolaFamilyCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Dati dell'account uguali per tutti i figli: le bacheche della scuola."""

    def __init__(
        self,
        hass,
        api: NuvolaApi,
        student_ids: list[int],
        documents: int,
        tracker: NewsTracker | None = None,
    ) -> None:
        self.api = api
        self.student_ids = student_ids
        self.documents = documents
        self.tracker = tracker

        super().__init__(
            hass,
            _LOGGER,
            name="Nuvola famiglia",
            update_interval=timedelta(minutes=UPDATE_INTERVAL_MINUTES),
        )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            # Le bacheche si scoprono: l'identificativo cambia da scuola a scuola.
            boards: dict[int, dict[str, Any]] = {}
            for student_id in self.student_ids:
                try:
                    found = await self.api.get_boards(student_id)
                except NuvolaApiError as err:
                    _LOGGER.debug("Bacheche non disponibili: %s", err)
                    continue
                for board in found:
                    if board.get("id") is not None:
                        boards.setdefault(
                            int(board["id"]), {"nome": board.get("nome"), "student": student_id}
                        )

            # Si leggono tutti i documenti (200 per richiesta): i non letti e le adesioni
            # si contano su tutti, `documents` decide solo quanti se ne mostrano.
            documents: list[dict[str, Any]] = []
            total = 0
            for board_id, board in boards.items():
                fetched = 0
                board_total: int | None = None
                while fetched < BOARD_FETCH_CAP:
                    try:
                        items, board_total = await self.api.get_board_documents(
                            board["student"], board_id, BOARD_PAGE_SIZE, fetched
                        )
                    except NuvolaApiError as err:
                        _LOGGER.debug("Documenti della bacheca non disponibili: %s", err)
                        break
                    documents.extend(
                        document_entry(item, board["nome"], board_id) for item in items
                    )
                    fetched += len(items)
                    if (
                        not items
                        or len(items) < BOARD_PAGE_SIZE
                        or (board_total is not None and fetched >= board_total)
                    ):
                        break
                total += board_total if board_total is not None else fetched

            documents.sort(
                key=lambda doc: (doc["pubblicato_il"] or "", doc["id"] or 0), reverse=True
            )
            new_documents: list[dict[str, Any]] = []
            if self.tracker is not None:
                keys = [f"{doc['bacheca_id']}:{doc['id']}" for doc in documents]
                new_documents = [
                    documents[i] for i in self.tracker.new("family", "documents", keys)
                ]
                await self.tracker.async_save()

            return {
                "boards": [board["nome"] for board in boards.values() if board["nome"]],
                "news": {"documents": new_documents},
                "documents": documents[: self.documents],
                "all_documents": documents,
                "total": total,
                "last_update": dt_util.utcnow(),
            }
        except NuvolaInvalidCredentials as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except (NuvolaAuthError, NuvolaApiError) as err:
            raise UpdateFailed(str(err)) from err

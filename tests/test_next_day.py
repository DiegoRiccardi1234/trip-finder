"""Le coincidenze del giorno dopo.

Chi parte la sera arriva allo scalo di notte e riparte al mattino: quella
seconda gamba cade nel giorno successivo. Finche' ogni tratta si chiedeva solo
per la data della ricerca, un Torino-Bari serale non poteva mai combinarsi con
il Bari-Matera delle sei e mezza, perche' nessuno lo aveva chiesto.
"""

from __future__ import annotations

import asyncio
from datetime import date, time, timedelta

import pytest

from app.models import Mode, SearchQuery
from app.routing import composer

from .conftest import BARI_C, MATERA_BUS, TORINO_PN, at, make_leg
from .conftest import DAY as LEG_DAY

DAY = date(2026, 12, 23)


def _path(*labels: str) -> composer.CandidatePath:
    points = [
        composer.Waypoint(label, label.title(), 45.0 - i, 7.0 + 3 * i, (TORINO_PN,))
        for i, label in enumerate(labels)
    ]
    return composer.CandidatePath(points)


def _query(**kwargs) -> SearchQuery:
    return SearchQuery(**{"origin": "Torino", "destination": "Matera", "date": DAY, **kwargs})


def test_il_giorno_dopo_si_chiedono_solo_le_tratte_dopo_la_partenza() -> None:
    paths = [
        _path("origin", "dest"),
        _path("origin", "hub:Bari", "dest"),
        _path("origin", "hub:Roma", "hub:Bari", "dest"),
    ]
    tasks = composer.next_day_tasks(paths, _query(depart_after=time(18, 30)))

    hop_origins = {hop_key[0] for hop_key, *_ in tasks}
    assert "origin" not in hop_origins
    assert all(provider.tier <= 1 for _, provider, _, _ in tasks)
    keys = [provider.route_key(o, d) for _, provider, o, d in tasks]
    assert len(keys) == len(set(keys))


def test_con_un_orario_di_arrivo_il_giorno_dopo_non_serve() -> None:
    """Chi deve arrivare entro un'ora del giorno stesso non usa gambe del
    giorno dopo: il ranker le scarterebbe comunque, chiederle e' spreco."""
    paths = [_path("origin", "hub:Bari", "dest")]
    assert composer.next_day_tasks(paths, _query(arrive_by=time(23, 0))) == []
    assert composer.next_day_tasks(paths, _query(max_changes=0)) == []


def test_treno_serale_e_pullman_del_mattino_dopo_si_combinano(torino, matera) -> None:
    query = _query(depart_after=time(18, 30), date=LEG_DAY)
    path = _path("origin", "hub:Bari", "dest")
    hop_in, hop_out = path.hops
    treno = make_leg("trenitalia", Mode.RAIL, TORINO_PN, BARI_C, at(19, 5), at(5, 50, 1), 70.0)
    mattino = make_leg("flixbus", Mode.BUS, BARI_C, MATERA_BUS, at(6, 30, 1), at(7, 45, 1), 9.0)
    stesso_giorno = make_leg("flixbus", Mode.BUS, BARI_C, MATERA_BUS, at(9), at(10, 15), 9.0)

    solo_oggi = composer.assemble(
        path, {hop_in.key: [treno], hop_out.key: [stesso_giorno]}, torino, matera, query
    )
    assert solo_oggi == []

    con_domani = composer.assemble(
        path, {hop_in.key: [treno], hop_out.key: [stesso_giorno, mattino]}, torino, matera, query
    )
    assert len(con_domani) == 1
    assert con_domani[0].arrive == mattino.arrive


def test_l_orario_di_partenza_vale_gia_mentre_si_compone(torino, matera) -> None:
    """La potatura tiene le combinazioni che arrivano prima. Senza l'orario
    minimo, sulla prima tratta vincevano i viaggi diurni, che il ranker poi
    scarta tutti, e il notturno che arriva a Bari al mattino era gia' sparito:
    il 23/12 Trenitalia 21:22 + FAL 07:49 non compariva fra i risultati."""
    query = _query(depart_after=time(18, 30), date=LEG_DAY)
    path = _path("origin", "hub:Bari", "dest")
    hop_in, hop_out = path.hops
    diurni = [
        make_leg("italobus", Mode.BUS, TORINO_PN, BARI_C, at(6, i % 60), at(16, i % 60), 30.0 + i)
        for i in range(composer.MAX_PARTIALS + 10)
    ]
    treno = make_leg("trenitalia", Mode.RAIL, TORINO_PN, BARI_C, at(21, 22), at(6, 15, 1), 70.0)
    sera = make_leg("flixbus", Mode.BUS, BARI_C, MATERA_BUS, at(17, 30), at(18, 45), 9.0)
    fal = make_leg("fal", Mode.RAIL, BARI_C, MATERA_BUS, at(7, 49, 1), at(9, 37, 1), 6.2)

    itineraries = composer.assemble(
        path, {hop_in.key: [*diurni, treno], hop_out.key: [sera, fal]}, torino, matera, query
    )

    assert [it.arrive for it in itineraries if treno in it.legs] == [fal.arrive]
    # I diurni partono prima dell'ora chiesta: non occupano posti nella potatura.
    assert all(treno in it.legs for it in itineraries)


class _FakeProvider:
    tier = 1

    def __init__(self, pid: str, times_out: bool = False) -> None:
        self.id = pid
        self.times_out = times_out
        self.contexts: list = []

    def scope(self, origin, dest):
        return None

    def route_key(self, origin, dest):
        return (self.id, origin.id, dest.id)

    async def search(self, origin, dest, ctx):
        self.contexts.append(ctx)
        if self.times_out:
            raise asyncio.TimeoutError
        return []


@pytest.mark.asyncio
async def test_il_servizio_chiede_il_giorno_dopo_senza_orario_e_lo_conta(
    monkeypatch, torino, matera
) -> None:
    from app.orchestrator import search_service

    primo = _FakeProvider("treno")
    secondo = _FakeProvider("pullman")
    lento = _FakeProvider("lento", times_out=True)
    path = _path("origin", "hub:Bari", "dest")
    hop_in, hop_out = path.hops
    failures: list[str] = []

    class Resolver:
        def resolve(self, value, **kwargs):
            return torino if value == "Torino" else matera

    async def is_open(*args, **kwargs):
        return False, ""

    async def record_failure(provider_id, *args, **kwargs):
        failures.append(provider_id)

    async def record_success(*args, **kwargs):
        return None

    monkeypatch.setattr(search_service, "get_resolver", lambda: Resolver())
    monkeypatch.setattr(search_service.circuit_breaker, "is_open", is_open)
    monkeypatch.setattr(search_service.circuit_breaker, "record_failure", record_failure)
    monkeypatch.setattr(search_service.circuit_breaker, "record_success", record_success)
    monkeypatch.setattr(search_service.composer, "plan", lambda *args: [path])
    monkeypatch.setattr(
        search_service.composer,
        "tasks_for_tier",
        lambda paths, query, tier: (
            [(hop_in.key, primo, TORINO_PN, BARI_C), (hop_out.key, secondo, BARI_C, MATERA_BUS)]
            if tier == 1 else []
        ),
    )
    monkeypatch.setattr(
        search_service.composer,
        "next_day_tasks",
        lambda paths, query: [
            (hop_out.key, secondo, BARI_C, MATERA_BUS),
            (hop_out.key, lento, BARI_C, MATERA_BUS),
        ],
    )
    service = search_service.SearchService()

    query = _query(depart_after=time(18, 30), allow_night=True)
    events = [event async for event in service.run(query, allow_ai_hubs=False)]

    plan = next(event.data for event in events if event.event == "plan")
    assert plan["requests"] == 4
    assert plan["next_day_requests"] == 2

    dates = sorted((ctx.date, ctx.depart_after) for ctx in secondo.contexts)
    assert dates == [(DAY, time(18, 30)), (DAY + timedelta(days=1), None)]
    assert primo.contexts[0].date == DAY
    # Il giorno dopo mantiene gli estremi della ricerca: senza, chi spende di
    # piu' solo sulla tratta cercata la scambierebbe per ogni tratta.
    assert secondo.contexts[-1].endpoints == primo.contexts[0].endpoints
    # Una richiesta del giorno dopo che sfora il tempo non apre il circuito:
    # e' un supplemento, non deve togliere i treni del giorno chiesto.
    assert "lento" not in failures

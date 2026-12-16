"""Offline MOTIS 2.10.2 schema fixtures; no live Transitous access."""
import json
from datetime import date
from urllib.parse import parse_qs, urlsplit

import pytest

from transitous_commute_client import client as mod
from transitous_commute_client.client import DAILY_CAP, MAX_BYTES, Transitous, fetch_json

TODAY = date(2026, 1, 5)
ARRIVAL = '2026-01-06T16:00:00Z'
CONTACT = 'https://example.org/contact'


def responses(url, user_agent):
    query = parse_qs(urlsplit(url).query)
    if '/geocode?' in url:
        name = query['text'][0].split(',')[0]
        return [{'name': name, 'country': 'US', 'lat': 39.8, 'lon': -89.65,
                 'areas': [{'name': 'Illinois', 'adminLevel': 4},
                           {'name': 'Springfield', 'adminLevel': 8}]}]
    return {'itineraries': [{'duration': 1800, 'legs': [
        {'mode': 'WALK', 'distance': 200}, {'mode': 'BUS'},
        {'mode': 'WALK', 'distance': 100}]}]}


def provider(cache=None, fetch=responses, persist=None, **kwargs):
    return Transitous({} if cache is None else cache, TODAY, fetch=fetch, persist=persist,
                      enabled=True, contact=CONTACT, **kwargs)


def test_disabled_client_makes_no_requests():
    cache = {}
    client = Transitous(cache, TODAY, enabled=False, contact=CONTACT,
                        fetch=lambda *a: pytest.fail('disabled'))
    assert client('Springfield, IL', 'Place, Springfield, IL', ARRIVAL) is None and cache == {}


def test_resolves_us_places_and_maps_journey():
    calls, saved, cache = [], [], {}
    def fetch(url, ua):
        assert saved[-1]['_transitous_calls'][TODAY.isoformat()] == len(calls) + 1
        calls.append((url, ua))
        return responses(url, ua)
    client = provider(cache, fetch, lambda: saved.append(json.loads(json.dumps(cache))))
    result = client('Springfield, IL', 'Place, Springfield, IL', ARRIVAL)
    assert result['status'] == 'ok' and result['rides'] == 1 and result['vehicles'] == ['BUS']
    assert result['total_min'] == 30 and result['longest_walk_m'] == 200
    query = parse_qs(urlsplit(calls[-1][0]).query)
    assert query['arriveBy'] == ['true'] and query['time'] == [ARRIVAL]
    assert query['fromPlace'] == ['39.8,-89.65']
    assert all(ua == f'{mod.APP_NAME}/{mod.VERSION} ({CONTACT})' for _, ua in calls)
    assert client('Springfield, IL', 'Place, Springfield, IL', ARRIVAL) == result
    assert len(calls) == 3


def test_daily_cap_counts_geocoding_errors_and_plan_across_instances():
    cache, calls = {}, []
    def fail(*args):
        calls.append(1)
        raise ValueError('malformed')
    for _ in range(DAILY_CAP + 4):
        assert provider(cache, fail)('Springfield, IL', 'Place, Springfield, IL', ARRIVAL) is None
    assert len(calls) == DAILY_CAP
    assert cache == {'_transitous_calls': {TODAY.isoformat(): DAILY_CAP}}


@pytest.mark.parametrize('change', ['foreign', 'wrong-state', 'wrong-town', 'ambiguous', 'bad-coordinates'])
def test_bad_geocoding_cannot_become_route_or_no_route(change):
    def fetch(url, ua):
        value = responses(url, ua)
        assert isinstance(value, list), 'must stop before planning'
        if change == 'foreign': value[0]['country'] = 'CA'
        if change == 'wrong-state': value[0]['areas'][0]['name'] = 'Ohio'
        if change == 'wrong-town': value[0]['areas'][1]['name'] = 'Elsewhere'
        if change == 'ambiguous': value.append({**value[0], 'lon': -88})
        if change == 'bad-coordinates': value[0]['lat'] = 200
        return value
    assert provider(fetch=fetch)('Station, Springfield, IL', 'Place, Springfield, IL', ARRIVAL) is None


@pytest.mark.parametrize('payload,expected', [
    ({'itineraries': []}, 'no-route'), ({}, None), ({'error': 'oops'}, None),
    ({'itineraries': [{'duration': 600, 'legs': [{'mode': 'CAR'}]}]}, None),
    ({'itineraries': [{'duration': 600, 'legs': [{'mode': 'BUS'}, {'mode': 'WALK'}]}]}, None),
])
def test_only_completed_empty_plan_means_no_route(payload, expected):
    def fetch(url, ua):
        return responses(url, ua) if '/geocode?' in url else payload
    result = provider(fetch=fetch)('Springfield, IL', 'Place, Springfield, IL', ARRIVAL)
    assert (result['status'] if result else None) == expected


@pytest.mark.parametrize('contact', ['', 'http://example.org', 'https://example.org\nX: injected', 'https://' + 'x' * 201])
def test_missing_or_invalid_contact_never_sends_requests(contact):
    cache = {}
    client = Transitous(cache, TODAY, enabled=True, contact=contact,
                        fetch=lambda *a: pytest.fail('invalid contact'))
    assert client('Springfield, IL', 'Place, Springfield, IL', ARRIVAL) is None and cache == {}


def test_transport_bounds_and_host_restriction(monkeypatch):
    import subprocess
    calls = []
    def run(argv, **kw):
        calls.append((argv, kw))
        return subprocess.CompletedProcess(argv, 0, '{"itineraries": []}\n200', '')
    monkeypatch.setattr(subprocess, 'run', run)
    ua = f'{mod.APP_NAME}/1 (https://example.org)'
    assert fetch_json('https://api.transitous.org/api/v6/plan?fromPlace=x', ua) == {'itineraries': []}
    argv, kw = calls[0]
    assert '--max-time' in argv and '--max-filesize' in argv
    assert '--location' not in argv and kw['timeout'] == 20
    with pytest.raises(ValueError):
        fetch_json('https://example.org/api/v6/plan?', ua)
    assert len(calls) == 1
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw:
        subprocess.CompletedProcess(a, 0, json.dumps({'padding': 'x' * MAX_BYTES}) + '\n200', ''))
    with pytest.raises(ValueError):
        fetch_json('https://api.transitous.org/api/v6/plan?', ua)


@pytest.mark.parametrize('code,body', [('429', '{}'), ('302', '{}'), ('200', 'not json')])
def test_http_and_schema_errors_are_quiet_unknown(monkeypatch, capsys, code, body):
    import subprocess
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw:
        subprocess.CompletedProcess(a, 0, body + '\n' + code, 'private server text'))
    with pytest.raises(ValueError, match='^Transitous request failed$'):
        fetch_json('https://api.transitous.org/api/v6/plan?', f'{mod.APP_NAME}/1')
    assert capsys.readouterr() == ('', '')


def test_one_place_listed_as_stop_and_place_resolves_to_the_first():
    """Live answers list a station twice, metres apart (2026-12-16 trial: 8 of 24 lookups lost)."""
    def fetch(url, ua):
        value = responses(url, ua)
        if isinstance(value, list):
            value.append({**value[0], 'lat': 39.8003, 'lon': -89.6503})  # ~40 m away
        return value
    calls = []
    result = provider(fetch=lambda u, a: (calls.append(u), fetch(u, a))[1])(
        'Station, Springfield, IL', 'Place, Springfield, IL', ARRIVAL)
    assert result and result['status'] == 'ok'
    assert parse_qs(urlsplit(calls[-1]).query)['fromPlace'] == ['39.8,-89.65']


def test_same_named_places_over_a_kilometre_apart_stay_unresolved():
    def fetch(url, ua):
        value = responses(url, ua)
        assert isinstance(value, list), 'must stop before planning'
        value.append({**value[0], 'lat': 39.812})  # ~1.3 km north
        return value
    assert provider(fetch=fetch)('Station, Springfield, IL', 'Place, Springfield, IL', ARRIVAL) is None


def test_place_lookups_are_reused_across_trips_and_days():
    cache, calls = {}, []
    def fetch(url, ua):
        calls.append(url)
        return responses(url, ua)
    client = provider(cache, fetch)
    client('Station, Springfield, IL', 'Place, Springfield, IL', ARRIVAL)
    client('Station, Springfield, IL', 'Office, Springfield, IL', ARRIVAL)
    assert sum('/geocode?' in u for u in calls) == 3  # the shared origin is asked once
    later = Transitous(cache, date(2026, 3, 1), fetch=fetch, enabled=True, contact=CONTACT)
    before = len(calls)
    later('Station, Springfield, IL', 'Place, Springfield, IL', ARRIVAL)
    assert len(calls) == before + 1  # 55 days on: places reused, only the plan is asked


def test_refused_place_is_asked_again_after_a_week_and_errors_are_not_saved():
    cache, calls = {}, []
    def refuse(url, ua):
        calls.append(url)
        return []
    provider(cache, refuse)('Station, Springfield, IL', 'Place, Springfield, IL', ARRIVAL)
    provider(cache, refuse)('Station, Springfield, IL', 'Place, Springfield, IL', ARRIVAL)
    assert len(calls) == 1
    Transitous(cache, date(2026, 1, 12), fetch=refuse, enabled=True, contact=CONTACT)(
        'Station, Springfield, IL', 'Place, Springfield, IL', ARRIVAL)
    assert len(calls) == 2
    def fail(url, ua):
        raise ValueError('down')
    fresh = {}
    provider(fresh, fail)('Station, Springfield, IL', 'Place, Springfield, IL', ARRIVAL)
    assert not any(k.startswith('_transitous_place') for k in fresh)


def test_a_real_sized_plan_answer_is_accepted(monkeypatch):
    """Live plan answers ran about 300 KB (10 itineraries); a 256 KB cap rejected them."""
    import subprocess
    body = json.dumps({'itineraries': [], 'padding': 'x' * 400_000})
    monkeypatch.setattr(subprocess, 'run', lambda *a, **kw:
        subprocess.CompletedProcess(a, 0, body + '\n200', ''))
    assert fetch_json('https://api.transitous.org/api/v6/plan?', f'{mod.APP_NAME}/1')['itineraries'] == []

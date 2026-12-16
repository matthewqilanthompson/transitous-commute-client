"""Small, conservative client for the Transitous (MOTIS) public transit API.

Schema: MOTIS v2.10.2. All geocoding and planning attempts share a daily cap.
Off by default. Unknown is None, never an empty journey.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import json
from collections.abc import Callable
from datetime import date
from urllib.parse import urlencode

from .us_states import STATE_NAMES, us_states

APP_NAME = 'transitous-commute-client'
VERSION = '0.1.0'
BASE = 'https://api.transitous.org/api/'
DAILY_CAP = 25
MAX_BYTES = 1048576  # live plan answers ran ~300 KB (10 itineraries, 2026-12-16)
MODES = {'BUS': 'BUS', 'COACH': 'INTERCITY_BUS', 'TRAM': 'TRAM', 'SUBWAY': 'SUBWAY',
         'FERRY': 'FERRY', 'REGIONAL_RAIL': 'RAIL', 'SUBURBAN': 'COMMUTER_TRAIN',
         'HIGHSPEED_RAIL': 'HIGH_SPEED_TRAIN', 'LONG_DISTANCE': 'HEAVY_RAIL',
         'NIGHT_RAIL': 'HEAVY_RAIL', 'FUNICULAR': 'FUNICULAR', 'AERIAL_LIFT': 'GONDOLA_LIFT'}


def user_agent(contact: str) -> str:
    """Application name, client version and a way of contact (Transitous usage policy)."""
    return f'{APP_NAME}/{VERSION} ({contact})'


def fetch_json(url: str, user_agent: str) -> dict | list:
    """Bounded public GET, no retry, redirects, or server-body diagnostics."""
    if not any(url.startswith(BASE + path + '?') for path in ('v1/geocode', 'v6/plan')):
        raise ValueError('Transitous request failed')
    if not user_agent.isprintable():
        raise ValueError('Transitous request failed')
    try:
        proc = subprocess.run(
            ['curl', '--disable', '--silent', '--proto', '=https', '--max-time', '15',
             '--max-filesize', str(MAX_BYTES), '--user-agent', user_agent,
             '--write-out', '\n%{http_code}', url], capture_output=True, text=True, timeout=20)
        body, _, status = proc.stdout.rpartition('\n')
        if proc.returncode or status != '200' or len(body.encode()) > MAX_BYTES:
            raise ValueError
        return json.loads(body)
    except (ValueError, OSError, subprocess.TimeoutExpired):
        raise ValueError('Transitous request failed') from None


def _coordinates(rows: list, address: str) -> str | None:
    """Require one exact name/town/state/country match; never pick a fuzzy top hit."""
    parts = [p.strip() for p in address.split(',')]
    states = us_states(address)
    if not isinstance(rows, list) or len(states) != 1 or len(parts) < 2:
        return None
    state = STATE_NAMES[next(iter(states))]
    town = parts[-2] if len(parts) > 2 else parts[0]
    normalize = lambda text: re.sub(r'[^a-z0-9]', '', str(text).casefold())
    matches = set()
    for row in rows:
        if not isinstance(row, dict) or row.get('country') != 'US':
            continue
        areas = row.get('areas')
        if not isinstance(areas, list) or any(not isinstance(a, dict) for a in areas):
            continue
        state_ok = any(a.get('adminLevel') == 4 and a.get('name') == state for a in areas)
        names = {normalize(a.get('name', '')) for a in areas if a.get('adminLevel', 0) > 4}
        names.add(normalize(row.get('name', '')))
        if (not state_ok or normalize(town) not in names
                or normalize(parts[0]) != normalize(row.get('name', ''))):
            continue
        lat, lon = row.get('lat'), row.get('lon')
        if (type(lat) not in (int, float) or type(lon) not in (int, float)
                or not math.isfinite(lat) or not math.isfinite(lon)
                or not -90 <= lat <= 90 or not -180 <= lon <= 180):
            continue
        matches.add(f'{lat},{lon}')
    return next(iter(matches)) if len(matches) == 1 else None


def summarize(payload: dict) -> dict | None:
    """Only scheduled public transit with measured walks can be scored."""
    if not isinstance(payload, dict) or payload.get('error'):
        return None
    trips = payload.get('itineraries')
    if not isinstance(trips, list):
        return None
    if not trips:
        return {'status': 'no-route', 'provider': 'Transitous'}
    results = []
    for trip in trips:
        if not isinstance(trip, dict):
            continue
        duration, legs = trip.get('duration'), trip.get('legs')
        if (type(duration) not in (int, float) or not 0 < duration < 86400
                or not isinstance(legs, list) or not legs):
            continue
        vehicles, walks = [], []
        for leg in legs:
            if not isinstance(leg, dict):
                break
            mode = leg.get('mode')
            if mode in MODES:
                vehicles.append(MODES[mode])
            elif mode == 'WALK' and type(leg.get('distance')) in (int, float) and 0 <= leg['distance'] < 100000:
                walks.append(leg['distance'])
            else:
                break
        else:
            if vehicles:
                results.append({'status': 'ok', 'provider': 'Transitous',
                                'total_min': math.ceil(duration / 60), 'rides': len(vehicles),
                                'vehicles': vehicles, 'longest_walk_m': max(walks, default=0)})
    return min(results, key=lambda r: r['total_min']) if results else None


class Transitous:
    """Off unless enabled, and never without an https contact URL.

    Set TRANSITOUS_ENABLED=1 and TRANSITOUS_CONTACT (an https URL) to turn it on.
    The caller owns the cache dict and any locking around it.
    """

    def __init__(self, cache: dict, today: date, persist: Callable | None = None,
                 fetch: Callable = fetch_json, enabled: bool | None = None,
                 contact: str | None = None):
        self.cache, self.today, self.persist, self.fetch = cache, today, persist, fetch
        self.enabled = os.environ.get('TRANSITOUS_ENABLED') == '1' if enabled is None else enabled
        self.contact = os.environ.get('TRANSITOUS_CONTACT', '') if contact is None else contact

    def _request(self, path: str, query: dict) -> dict | list | None:
        calls = self.cache.setdefault('_transitous_calls', {})
        day = self.today.isoformat()
        if calls.get(day, 0) >= DAILY_CAP:
            return None
        calls[day] = calls.get(day, 0) + 1
        if self.persist:
            self.persist()
        return self.fetch(BASE + path + '?' + urlencode(query), user_agent(self.contact))

    def __call__(self, origin: str, destination: str, arrival: str) -> dict | None:
        if (not self.enabled or not self.contact.startswith('https://')
                or not self.contact.isprintable() or len(self.contact) > 200):
            return None
        ck = f'_transitous:v1:{origin}|{destination}|{arrival}'.casefold()
        saved = self.cache.get(ck)
        if isinstance(saved, dict) and saved.get('date') == self.today.isoformat():
            return saved['result']
        try:
            start = _coordinates(self._request('v1/geocode', {'text': origin, 'numResults': 5}), origin)
            if not start:
                return None
            end = _coordinates(self._request('v1/geocode', {'text': destination, 'numResults': 5}), destination)
            if not end:
                return None
            result = summarize(self._request('v6/plan', {
                'fromPlace': start, 'toPlace': end, 'time': arrival, 'arriveBy': 'true',
                'numItineraries': 3, 'transitModes': ','.join(MODES),
                'preTransitModes': 'WALK', 'postTransitModes': 'WALK'}))
        except (ValueError, TypeError, OSError, RuntimeError, subprocess.TimeoutExpired):
            return None
        if result is not None:
            self.cache[ck] = {'date': self.today.isoformat(), 'result': result}
            if self.persist:
                self.persist()
        return result

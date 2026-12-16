# transitous-commute-client

A small, conservative Python client for the [Transitous](https://transitous.org) public transit
routing API (MOTIS v2.10.2). Given an origin and a destination written as US place names, it
answers one question: is there a scheduled public-transit trip that arrives by a given time,
and how long is it, how many rides does it take, and how far is the longest walk?

It is deliberately strict:

- **Off by default.** It makes no request unless it is enabled and has an `https` contact URL.
- **Exact places only.** A geocoding result must match the name, town, state and country,
  and every match must lie within 1 km of the first (a station is often listed both as a
  stop and as a place); two different places return `None` instead of a guess.
- **Places are looked up once.** A resolved place is reused for 90 days and a refused one for
  7; request errors and lookups skipped by the daily cap are never saved.
- **Unknown stays unknown.** Errors, timeouts and malformed answers return `None`; only a
  completed search with no itineraries is reported as `no-route`.
- **Light on the service.** At most 100 requests per day (geocoding and planning together),
  one-day caching, no retries, 15-second timeout, 1 MB response cap (a real 10-trip answer is about 300 KB), Transitous host only.

## Use

```python
from datetime import date
from transitous_commute_client import Transitous

cache = {}  # persist this between runs to keep the daily cap and cache
planner = Transitous(cache, date.today(), enabled=True,
                     contact="https://github.com/<owner>/transitous-commute-client")
print(planner("Springfield, IL", "Capitol Building, Springfield, IL", "2026-01-06T16:00:00Z"))
# {'status': 'ok', 'provider': 'Transitous', 'total_min': 30, 'rides': 1,
#  'vehicles': ['BUS'], 'longest_walk_m': 200}
```

Or set `TRANSITOUS_ENABLED=1` and `TRANSITOUS_CONTACT=<https URL>` in the environment.
Requests require `curl` on the PATH.

## Transitous usage policy

This client follows the [Transitous API usage policy](https://transitous.org/api/):

- It is open source (MIT) and non-commercial, and it is light on resources (at most 100 requests a day, well under the ~720 at which Transitous asks to be contacted).
- Every request sends a `User-Agent` with the application name, client version and a way of
  contact: `transitous-commute-client/0.1.0 (<contact URL>)`.
- **If you display results, link to <https://transitous.org/sources/> in a visible place**, and
  follow the [OpenStreetMap attribution guidelines](https://www.openstreetmap.org/copyright):
  "Routing data: Transitous and its sources; map data © OpenStreetMap contributors."

Consider supporting [Transitous](https://transitous.org). This project is not affiliated
with Transitous or MOTIS.

## Tests

```sh
python -m pytest -q
```

The tests use recorded-shape fixtures only and never contact the service.

## License

MIT. See [LICENSE](LICENSE).

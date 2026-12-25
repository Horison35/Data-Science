"""Run against the published port. Uses only Python's standard library."""
from concurrent.futures import ThreadPoolExecutor
import json
import sys
from urllib.request import urlopen, Request
from urllib.error import HTTPError

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8090"


def check(path, status=200, method="GET"):
    try:
        response = urlopen(Request(BASE+path, method=method), timeout=5)
    except HTTPError as exc:
        response = exc
    with response:
        assert response.status == status, (path, response.status)
        if path == "/metrics":
            return response.read().decode()
        return json.load(response)


def query(i):
    data = check(f"/recommend?visitorid={i}&k=20")
    assert len(set(data["recommendations"])) == 20
    assert data["visitorid"] == i


if __name__ == "__main__":
    print(check("/health"))
    warm = check("/recommend?visitorid=257597&k=5")
    cold = check("/recommend?visitorid=99999999&k=5")
    print(warm, cold)
    assert warm["recommendations"] == [355908, 16813, 97139, 235771, 280375]
    assert cold["recommendations"] == [17114, 76060, 245085, 461686, 320130]
    assert warm["source"] == "personalized" and cold["source"] == "popular"
    for path in ["", "?visitorid=x", "?visitorid=0&k=21", "?visitorid=2&k=0", "?visitorid=0&k=2&k=3"]:
        assert "error" in check("/recommend"+path, 400)
    check("/recommend", 405, "POST")
    check("/other", 404)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(query, range(100)))
    metrics = check("/metrics")
    for marker in ["retail_requests_total", 'code="400"', 'source="popular"',
                   'source="personalized"', "retail_request_seconds_bucket"]:
        assert marker in metrics, marker
    print("OK: documented examples, 4xx responses, 100 concurrent-batch requests, metrics")

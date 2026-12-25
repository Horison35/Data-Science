"""HTTP interface. Production entry point: waitress-serve --call service.app:create_app."""
import re
import time

from flask import Flask, Response, g, jsonify, request
from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest
from prometheus_client.exposition import CONTENT_TYPE_LATEST
from werkzeug.exceptions import HTTPException

from .snapshot import Snapshot


def number(raw, minimum, maximum):
    if not raw or not re.fullmatch(r"[0-9]{1,19}", raw):
        return None
    value = int(raw)
    return value if minimum <= value <= maximum else None


def create_app(model_dir="service/snapshot"):
    app = Flask(__name__, static_folder=None)
    model = Snapshot(model_dir)
    registry = CollectorRegistry()
    calls = Counter("retail_requests", "Completed requests", ["endpoint", "code"], registry=registry)
    returned = Counter("retail_recommendations", "Successful lists", ["source"], registry=registry)
    latency = Histogram("retail_request_seconds", "HTTP duration", ["endpoint"], registry=registry)

    @app.before_request
    def start():
        g.start = time.perf_counter()

    @app.after_request
    def record(response):
        route = request.endpoint or "unknown"
        calls.labels(route, response.status_code).inc()
        latency.labels(route).observe(time.perf_counter()-g.start)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(error):
        response = error.get_response()
        response.data = app.json.dumps({"error": error.name})
        response.content_type = "application/json"
        return response

    @app.get("/")
    def info():
        return jsonify(example="/recommend?visitorid=257597&k=5", health="/health", metrics="/metrics")

    @app.get("/health")
    def health():
        return jsonify(status="ok", model=model.meta["strategy"], cutoff=model.meta["cutoff"])

    @app.get("/metrics")
    def metrics():
        return Response(generate_latest(registry), content_type=CONTENT_TYPE_LATEST)

    @app.get("/recommend")
    def recommend():
        args = request.args
        if set(args) - {"visitorid", "k"} or any(len(args.getlist(x)) != 1 for x in args):
            return jsonify(error="Unknown or repeated parameter"), 400
        visitor = number(args.get("visitorid"), 0, 2**63-1)
        if visitor is None:
            return jsonify(error="visitorid must be an integer from 0 to 9223372036854775807"), 400
        k = number(args.get("k", "10"), 1, 20)
        if k is None:
            return jsonify(error="k must be an integer from 1 to 20"), 400
        items, source = model.recommend(visitor, k)
        returned.labels(source).inc()
        return jsonify(visitorid=visitor, k=k, recommendations=items, source=source)

    return app

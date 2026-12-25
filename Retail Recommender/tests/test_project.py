import json
from pathlib import Path
import tempfile
import unittest

import polars as pl
from service.app import create_app
from recommender import Recommender
from train import fit, evaluate, WEEK


class ServiceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = create_app().test_client()
        cls.model = Recommender()

    def test_examples(self):
        for visitor, source, first in [(257597, "personalized", 355908), (99999999, "popular", 17114)]:
            data = self.client.get(f"/recommend?visitorid={visitor}&k=5").get_json()
            self.assertEqual(data["source"], source)
            self.assertEqual(data["recommendations"][0], first)
            self.assertEqual(len(data["recommendations"]), 5)

    def test_invalid_queries(self):
        for query in ["", "visitorid=", "visitorid=-1", "visitorid=1.5", "visitorid=abc",
                      "visitorid=9223372036854775808", "visitorid=1&k=0", "visitorid=2&k=21",
                      "visitorid=2&k=", "visitorid=1&k=2&k=2", "visitorid=0&visitorid=1",
                      "visitorid=2&n=3", "visitorid=" + "1"*5000]:
            with self.subTest(query=query[:50]):
                response = self.client.get("/recommend?" + query)
                self.assertEqual(response.status_code, 400)
                self.assertIn("error", response.get_json())

    def test_routes(self):
        self.assertEqual(self.client.post("/recommend").status_code, 405)
        self.assertEqual(self.client.get("/absent").status_code, 404)
        self.assertEqual(self.client.get("/health").json["status"], "ok")
        self.assertEqual(self.client.get("/recommend?visitorid=0").json["k"], 10)
        metrics = self.client.get("/metrics").text
        for key in ["retail_requests_total", "retail_recommendations_total", "retail_request_seconds_count"]:
            self.assertIn(key, metrics)
        self.assertNotIn("visitorid", metrics)

    def test_catalog_invariants(self):
        m = self.model
        for u in range(0, m.meta["users"], 431):
            items, _ = m.recommend(u, 20)
            self.assertEqual(len(set(items)), 20)
            self.assertFalse(set(items).intersection(m.indices["bought"][u]))
            self.assertTrue(all(m.stock[i] for i in items))
            self.assertEqual(m.recommend(u, 5)[0], items[:5])

    def test_saved_scores(self):
        for stage in ["validation", "test"]:
            report = json.loads(Path(f"results/{stage}.json").read_text())
            self.assertEqual(report["selected"], self.model.meta["strategy"])
            for name, result in report["scores"].items():
                for group, score in result.items():
                    folds = [f["scores"][name][group] for f in report["folds"]]
                    self.assertAlmostEqual(score["recall10"], sum(
                        x["cases"]*x["recall10"] for x in folds) / score["cases"])


class TimeTests(unittest.TestCase):
    def test_future_changes_do_not_affect_snapshot(self):
        events = pl.DataFrame({"timestamp": [1]*30+[2, 3], "visitorid": list(range(30))+[0, 0],
                               "itemid": list(range(30))+[1, 0], "event": ["view"]*31+["transaction"]})
        props = pl.DataFrame({"timestamp": [1]*30+[3], "itemid": list(range(30))+[0],
                              "property": ["available"]*31, "value": [1]*30+[0]})
        with tempfile.TemporaryDirectory() as left, tempfile.TemporaryDirectory() as right:
            fit(events, props, {}, 3, Path(left), "intent")
            fit(events.head(31), props.head(30), {}, 3, Path(right), "intent")
            for file in Path(left).iterdir():
                self.assertEqual(file.read_bytes(), (Path(right)/file.name).read_bytes())

    def test_target_window_and_deduplication(self):
        m = Recommender()
        hit = m.recommend(0, 10)[0][0]
        events = pl.DataFrame({"timestamp": [0, 1, 1, 2, WEEK+1], "visitorid": [0]*5,
                               "itemid": [0, hit, hit, 999999, 0], "event": ["transaction"]*5})
        row, = evaluate(m, events, 1, ["intent"])
        self.assertEqual(row["recall"], 0.5)
        self.assertEqual(row["hit"], 1)


if __name__ == "__main__":
    unittest.main()

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
from unittest.mock import Mock, patch

from router import local_model, remember, route


class Routing(unittest.TestCase):
    def setUp(self):
        self.data = {"buttons": ["go"], "handlers": [], "private": "ignore"}
        self.models = {"menu": "small", "flow": "large"}

    def run_case(self, **kw):
        return route("interaction", "go", self.data, self.models, **kw)

    def test_memory_is_scoped_and_reopened(self):
        with TemporaryDirectory() as tmp:
            db = Path(tmp) / "history.db"
            self.assertEqual(remember(db, "go", "interaction", "HOLD"), "NEW")
            self.assertEqual(remember(db, "go", "visibility", "HUMAN REVIEW"), "NEW")
            self.assertEqual(remember(db, "go", "interaction", "HUMAN REVIEW"), "HOLD")

    def test_scope(self):
        rows, state = route("visibility", "go", self.data, self.models)
        self.assertEqual(rows, [("menu", "small", 1, "PASS")])
        self.assertEqual(state, "HUMAN REVIEW")
        self.assertEqual(self.run_case()[1], "HOLD")

    def test_parallel_context_and_pins(self):
        both = Barrier(2, timeout=3)
        self.data["handlers"].append("go")
        seen = {}

        def ask(model, skill, packet):
            seen[model] = set(packet)
            both.wait()
            return "PASS"

        self.assertEqual(self.run_case(ask=ask)[1], "HUMAN REVIEW")
        self.assertEqual(
            seen, {"small": {"action", "buttons"}, "large": {"action", "handlers"}}
        )

    def test_unfounded_pass(self):
        rows, state = self.run_case(ask=Mock(return_value="PASS"))
        self.assertEqual((rows[1][-1], state), ("CONFLICT", "HOLD"))

    def test_retry_only_failed_role(self):
        self.data["handlers"].append("go")
        flow = Mock(side_effect=[TimeoutError(), "PASS"])
        menu = Mock(return_value="PASS")
        rows, state = self.run_case(
            ask=lambda m, s, p: (flow if m == "large" else menu)()
        )
        self.assertEqual(
            (menu.call_count, flow.call_count, state), (1, 2, "HUMAN REVIEW")
        )
        self.assertEqual(rows[1][2], 2)

    def test_bad_output(self):
        for ask, count in [
            (Mock(return_value="maybe"), 1),
            (Mock(side_effect=TimeoutError), 2),
            (Mock(side_effect=ValueError), 1),
        ]:
            self.assertEqual(
                route("visibility", "go", self.data, self.models, ask)[1], "HOLD"
            )
            self.assertEqual(ask.call_count, count)

    def test_preflight(self):
        ask = Mock()
        self.models["flow"] = ""
        with self.assertRaises(ValueError):
            self.run_case(ask=ask)
        ask.assert_not_called()

    @patch("router.HTTPConnection")
    def test_adapter_contract(self, connect):
        conn = connect.return_value
        response = conn.getresponse.return_value
        response.status = 200
        for name, reason, expected in [
            ("small", "stop", "PASS"),
            ("other", "stop", "ERROR"),
            ("small", "length", "ERROR"),
        ]:
            choice = {"finish_reason": reason, "message": {"content": "PASS"}}
            response.read.return_value = json.dumps(
                {"model": name, "choices": [choice]}
            )
            rows, _ = route("visibility", "go", self.data, self.models, local_model)
            self.assertEqual(rows[0][-1], expected)
            self.assertNotIn("private", conn.request.call_args.args[2])
        self.assertEqual(conn.close.call_count, 3)

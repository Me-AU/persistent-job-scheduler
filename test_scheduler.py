import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from scheduler import Schedule, inspect_state, tick


class SchedulerTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "state.db"
        self.sc = Schedule(start=540, interval=15)

    def test_boundaries(self):
        for now, count in [(539, 0), (540, 1), (540, 0), (554, 0), (555, 1), (550, 0)]:
            with self.subTest(now=now):
                self.assertEqual(len(tick(self.db, self.sc, now, lambda due: [])), count)

    def test_downtime_does_not_skip_slots(self):
        results = tick(self.db, self.sc, 574, lambda due: [str(due)])
        self.assertEqual([r["due"] for r in results], [540, 555, 570])
        self.assertEqual([r["actual"] for r in results], [574, 574, 574])
        self.assertEqual(inspect_state(self.db)["next_due"], 585)

    def test_overlap_across_and_within_snapshots(self):
        feed = {540: ["A", "B", "A"], 555: ["B", "C"], 570: ["C", "D"]}
        runs = tick(self.db, self.sc, 570, feed.__getitem__)
        self.assertEqual([r["added"] for r in runs], [["A", "B"], ["C"], ["D"]])
        self.assertEqual([r["skipped"] for r in runs], [["A"], ["B"], ["C"]])

    def test_replay_is_a_no_op(self):
        tick(self.db, self.sc, 540, lambda _: ["A"])
        before = inspect_state(self.db)
        self.assertEqual(tick(self.db, self.sc, 540, self.fail), [])
        self.assertEqual(inspect_state(self.db), before)

    def test_process_loss_mid_slot(self):
        # The child exits after SQLite has inserted B and before writing the receipt.
        child = """
import os, sys
from scheduler import Schedule, tick
def feed(due):
    if due == 540:
        yield "A"
    else:
        yield "B"
        os._exit(17)
tick(sys.argv[1], Schedule(540, 15), 555, feed)
"""
        r = subprocess.run([sys.executable, "-B", "-c", child, str(self.db)],
                           cwd=Path(__file__).parent, timeout=30, check=False)
        self.assertEqual(r.returncode, 17)
        state = inspect_state(self.db)
        self.assertEqual(state["items"], ["A"])
        self.assertEqual(state["next_due"], 555)
        self.assertEqual(len(state["receipts"]), 1)
        runs = tick(self.db, self.sc, 558, lambda _: ["A", "B"])
        self.assertEqual(runs, [dict(due=555, actual=558, added=["B"], skipped=["A"])])

    def test_bad_record_rolls_back_its_slot(self):
        with self.assertRaises(ValueError):
            tick(self.db, self.sc, 540, lambda _: ["A", " "])
        self.assertEqual(inspect_state(self.db), dict(items=[], receipts=[], next_due=540))

    def test_missing_snapshot_remains_due(self):
        with self.assertRaises(KeyError):
            tick(self.db, self.sc, 555, {540: []}.__getitem__)
        self.assertEqual(inspect_state(self.db)["next_due"], 555)

    def test_refuse_schedule_change(self):
        tick(self.db, self.sc, 540, lambda _: [])
        with self.assertRaises(ValueError):
            tick(self.db, Schedule(540, 30), 570, lambda _: [])

    def test_interval_must_advance(self):
        for interval in (0, -1, 1.5):
            with self.assertRaises(ValueError):
                Schedule(0, interval)


if __name__ == "__main__":
    unittest.main()

"""Advance a durable, single-stream schedule with caller-supplied UTC minutes."""
import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass


@dataclass(frozen=True)
class Schedule:
    start: int       # first due minute
    interval: int    # fixed minutes between jobs

    def __post_init__(self):
        if type(self.start) is not int or type(self.interval) is not int or self.interval <= 0:
            raise ValueError("Supply an integer start and positive integer interval")


def setup(db, schedule):
    db.executescript("""
        CREATE TABLE IF NOT EXISTS clock (
            singleton INTEGER PRIMARY KEY CHECK(singleton = 1),
            start INTEGER NOT NULL,
            interval INTEGER NOT NULL,
            due INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS items (
            item TEXT PRIMARY KEY NOT NULL,
            first_due INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS receipts (
            due INTEGER PRIMARY KEY,
            actual INTEGER NOT NULL,
            added TEXT NOT NULL,
            skipped TEXT NOT NULL
        );
    """)
    with db:
        db.execute("INSERT OR IGNORE INTO clock VALUES (1, ?, ?, ?)",
                   (schedule.start, schedule.interval, schedule.start))
    if db.execute("SELECT start, interval FROM clock").fetchone() != (schedule.start, schedule.interval):
        raise ValueError("This database belongs to a different schedule")


def tick(path, schedule, now, snapshot):
    """Commit each due slot separately. snapshot(due) must yield stable item IDs.

    This intentionally calls a local, read-only fixture inside the transaction.
    Never perform a remote side effect in the iterator.
    """
    if type(now) is not int:
        raise ValueError("Expected the current minute as an integer")
    results = []
    with closing(sqlite3.connect(path)) as db:
        setup(db, schedule)
        while True:
            with db:
                db.execute("BEGIN IMMEDIATE")
                due, = db.execute("SELECT due FROM clock").fetchone()
                if now < due:
                    break
                added, skipped = [], []
                for item in snapshot(due):
                    if not isinstance(item, str) or not item.strip():
                        raise ValueError("Each item needs a nonempty string ID")
                    cur = db.execute("INSERT INTO items VALUES (?, ?) ON CONFLICT(item) DO NOTHING",
                                     (item, due))
                    (added if cur.rowcount else skipped).append(item)
                db.execute("INSERT INTO receipts VALUES (?, ?, ?, ?)",
                           (due, now, json.dumps(added), json.dumps(skipped)))
                db.execute("UPDATE clock SET due = ?", (due + schedule.interval,))
            results.append(dict(due=due, actual=now, added=added, skipped=skipped))
    return results


def inspect_state(path):
    with closing(sqlite3.connect(path)) as db:
        due, = db.execute("SELECT due FROM clock").fetchone()
        return {
            "next_due": due,
            "items": [i for i, in db.execute("SELECT item FROM items ORDER BY item")],
            "receipts": [
                dict(due=d, actual=a, added=json.loads(n), skipped=json.loads(s))
                for d, a, n, s in db.execute("SELECT * FROM receipts ORDER BY due")
            ],
        }

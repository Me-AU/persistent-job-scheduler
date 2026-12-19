# Recovering missed searches without duplicating listings

<a name="persistent-job-scheduler"></a>

Two overdue searches can return the same freelance opportunity. Both searches need to finish, but the listing should appear only once. In my opportunity monitor, I tracked scheduled runs separately from the listings already seen.

This independent Python example puts the new listing IDs, the completed search and the next due time into one SQLite transaction. A crash before commit leaves the search due for another attempt.

**Try the 09:32 restart.** One overdue search returns B and C. The other returns C and D. With B already on file, the scheduler saves **C and D once each**. Replaying the same minute adds nothing.

[![Python tests](https://github.com/Me-AU/persistent-job-scheduler/actions/workflows/tests.yml/badge.svg)](https://github.com/Me-AU/persistent-job-scheduler/actions/workflows/tests.yml)

The clock and feeds are simulated. A write at 09:15 rolls back, leaving that search due alongside the 09:30 search. This example tests local recovery only. It sends no notifications.

![The failed 09:15 slot rolls back. Both the 09:15 and 09:30 snapshots run at 09:32, adding C and D. An immediate replay adds nothing.](example/timeline.svg)

## Run the example

Use Python 3.10+ with the standard SQLite module. From the repository root run

```sh
python demo.py
python -m unittest -v
```

The demo creates a temporary database, opens it afresh for each tick, and saves `build/timeline.svg` and `build/run.json`. Compare them with the [timeline](example/timeline.svg) and [event log](example/run.json). Each invocation starts a new isolated run.

- At 09:00 the first snapshot saves A and B.
- The 09:15 simulation raises an exception after inserting C. That transaction rolls back and the clock stays at 09:15.
- At 09:32 two old slots commit separately. The first skips B and adds C. The second skips C and adds D.
- A second call at 09:32 does no work. The 09:45 snapshot still admits E, bringing the total to **five unique items**. The next slot is 10:00.

The [test suite](test_scheduler.py) also forces a separate Python process to exit inside a partial write. On restart, the previously committed slot survives and the interrupted slot is still due.

## Use a persistent database

```python
from scheduler import Schedule, inspect_state, tick

plan = Schedule(start=540, interval=15)
feed = {540: ["A", "B"], 555: ["B", "C"], 570: ["C", "D"]}
print(tick("local.sqlite", plan, now=572, snapshot=feed.__getitem__))
print(inspect_state("local.sqlite"))
```

Here 540 is 09:00 in minutes from a fixed UTC origin. The first invocation with an empty database returns three receipts. Running it again with the same file and clock returns an empty list. Keep the origin and schedule stable across calls.

## Why one transaction per slot?

[The scheduler](scheduler.py) takes a SQLite write lock before reading the next due minute. It inserts new IDs, saves a receipt with due and actual times, and advances the clock together. If a snapshot is absent, the caller gets an error and that slot stays due. Earlier slots remain committed. An empty snapshot is valid and advances the clock.

This trades a longer lock for a small failure boundary. The snapshot function should read local, reproducible data. The design assumes a single logical feed with stable IDs and historical snapshots. It cannot recover items that vanished from a live feed before collection. The uniqueness guarantee covers local item IDs in one database. External notifications and remote writes require their own delivery contract.

## Context

This independent example explores those decisions without live accounts, integrations or private records. To see a different failure boundary, [Batch Recovery](https://github.com/Me-AU/batch-recovery-demo) resumes an interrupted batch from committed records.

[Scheduling case study](https://github.com/Me-AU/engineering-case-studies/blob/main/cases/scheduled-collection.md) · [Syed Ahsan Ullah Tanweer](https://github.com/Me-AU)

"""Generate a deterministic recovery timeline from an isolated SQLite run."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import escape

from scheduler import Schedule, inspect_state, tick

SCHEDULE = Schedule(start=540, interval=15)
FEED = {
    540: ["A", "B"],
    555: ["B", "C"],
    570: ["C", "D"],
    585: ["B", "D", "E"],
}


def scenario(db):
    events = []

    def interrupted(due):
        yield FEED[due][1]
        raise InterruptedError("Stopped after the first insert")

    def run(now, action, fetch=FEED.__getitem__):
        try:
            receipts = tick(db, SCHEDULE, now, fetch)
        except InterruptedError:
            if action != "Interrupted":
                raise
            receipts = []
        state = inspect_state(db)
        events.append(dict(action=action, now=now, saved=state["items"], due=state["next_due"],
                           receipts=receipts))

    run(540, "First run")
    run(555, "Interrupted", interrupted)
    run(572, "Catch-up")
    run(572, "Replay")
    run(585, "Next slot")
    if events[1]["saved"] != ["A", "B"] or events[1]["due"] != 555:
        raise AssertionError("The interrupted write was not rolled back")
    if events[3]["receipts"] or events[-1]["saved"] != list("ABCDE"):
        raise AssertionError("Unexpected replay or missing new item")
    return {"snapshots": FEED, "events": events, "final": inspect_state(db)}


def hm(minutes):
    return f"{minutes // 60:02d}:{minutes % 60:02d}"


def chart(data):
    ink, muted, green, amber = "#142e3a", "#506875", "#066354", "#9b3e21"
    pieces = ['<svg xmlns="http://www.w3.org/2000/svg" width="1120" height="600" viewBox="0 0 1120 600" role="img">',
              '<title>Recovery after an interrupted slot</title>',
              '<desc>Two overdue slots run at 09:32. Replaying that timestamp adds no records.</desc>',
              '<rect width="1120" height="600" rx="18" fill="#f1f6f5"/>',
              '<rect width="1120" height="114" rx="18" fill="#10343d"/>',
              '<rect y="90" width="1120" height="24" fill="#10343d"/>']

    def text(x, y, value, size=20, color=ink, weight=400, font="Arial,sans-serif"):
        pieces.append(f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
                      f'font-family="{font}" fill="{color}">{escape(str(value))}</text>')

    def row(y, color):
        pieces.append(f'<rect x="24" y="{y-34}" width="1072" height="52" rx="8" fill="{color}"/>')

    text(42, 38, "PERSISTENT JOB SCHEDULER     /     FICTIONAL FEED     /     UTC", 15, "#ace4d6", 700)
    text(42, 85, "Two overdue slots, one restart", 34, "#ffffff", 700)
    text(851, 80, f'{len(data["final"]["items"])} unique items', 24, "#f5ce74", 700)
    xs = [46, 195, 390, 535, 670, 820, 955]
    for x, label in zip(xs, ["ACTUAL", "ACTION", "DUE", "NEW", "SKIP", "SAVED", "NEXT DUE"]):
        text(x, 157, label, 15, muted, 700)
    y = 211
    due = SCHEDULE.start
    saved = 0
    for event in data["events"]:
        for r in event["receipts"] or [None]:
            action = event["action"]
            fill = {"Catch-up": "#d8eee7", "Interrupted": "#f9e5d8"}.get(action, "white")
            row(y, fill)
            if r:
                saved += len(r["added"])
                due = r["due"] + SCHEDULE.interval
            values = [hm(event["now"]), action,
                      hm(r["due"]) if r else ("None" if action == "Replay" else hm(due)),
                      ", ".join(r["added"]) if r else ("Rolled back" if action == "Interrupted" else "0"),
                      ", ".join(r["skipped"]) if r and r["skipped"] else "—", saved, hm(due)]
            for j, (x, v) in enumerate(zip(xs, values)):
                color = amber if action == "Interrupted" else green if action == "Catch-up" else ink
                text(x, y, v, 19, color, 700 if j in (1, 3) else 400)
            y += 58
    text(44, 564, "A slot advances only when its items and receipt commit together.", 20, ink, 600)
    pieces.append("</svg>")
    return "\n".join(pieces) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("build"))
    out = parser.parse_args().out
    out.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=out) as tmp:
        data = scenario(Path(tmp) / "demo.sqlite")
    (out / "run.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf8", newline="\n")
    (out / "timeline.svg").write_text(chart(data), encoding="utf8", newline="\n")
    for r in data["final"]["receipts"]:
        print(f'{hm(r["due"])} due / {hm(r["actual"])} ran / +{r["added"]} skipped {r["skipped"]}')
    print("Replay added 0. Five distinct IDs saved. Next due", hm(data["final"]["next_due"]))


if __name__ == "__main__":
    main()

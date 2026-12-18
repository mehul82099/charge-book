#!/usr/bin/env python3
"""charge-book: what each charging stop actually delivered, and what it cost.

A charger's rating is not what your car got. This keeps each stop (queue
minutes, charging minutes, kWh added, what you paid) and reports per charger
the average power it really gave you, the cost per kWh, the queue time, and
flags for a charger far below its rating on your car and for any queue at all.

Zero dependencies, Python 3.9+. Data is one JSON file, replaced atomically.
"""
import argparse
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

DEFAULT_FILE = "charge-book.json"


class BookError(Exception):
    pass


def parse_date(text):
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise BookError("bad date %r, use YYYY-MM-DD" % text)


def parse_amount(text):
    """Rupee amount to integer paise. Rejects negatives and >2 decimals."""
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise BookError("bad amount %r" % text)
    if not value.is_finite() or value < 0:
        raise BookError("amount must be zero or more: %r" % text)
    paise = value * 100
    if paise != paise.to_integral_value():
        raise BookError("amount has more than 2 decimals: %r" % text)
    return int(paise)


def parse_kwh(text):
    """Energy in kWh to hundredths of a kWh."""
    try:
        value = Decimal(text)
    except InvalidOperation:
        raise BookError("bad kWh %r" % text)
    if not value.is_finite() or value < 0:
        raise BookError("kWh must be zero or more: %r" % text)
    if value != value.quantize(Decimal("0.01")):
        raise BookError("kWh has more than 2 decimals: %r" % text)
    return int(value * 100)


def parse_minutes(text, label):
    try:
        value = int(text)
    except (TypeError, ValueError):
        raise BookError("bad %s %r, use whole minutes" % (label, text))
    if value < 0:
        raise BookError("%s must be zero or more" % label)
    return value


def fmt_amount(paise):
    sign = "-" if paise < 0 else ""
    paise = abs(paise)
    return "Rs %s%d.%02d" % (sign, paise // 100, paise % 100)


def fmt_kwh(hundredths):
    return "%.2f kWh" % (hundredths / 100.0)


def fmt_kw(hundredths, minutes):
    """Average power over a charging session, one decimal place."""
    if minutes <= 0:
        return None
    value = Decimal(hundredths) / Decimal(100) * Decimal(60) / Decimal(minutes)
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


def stops_text(count):
    return "1 stop" if count == 1 else "%d stops" % count


def slug(name):
    s = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    if not s:
        raise BookError("name needs letters or digits")
    return s


def load(path):
    if not os.path.exists(path):
        return {"chargers": {}, "stops": [], "next_stop": 1}
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        raise BookError("cannot read %s: %s" % (path, exc))
    for key in ("chargers", "stops", "next_stop"):
        if key not in data:
            raise BookError("%s is not a charge-book file" % path)
    return data


def save(path, data):
    directory = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(prefix=".charge-book-", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, sort_keys=True)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def find_charger(data, name):
    key = slug(name)
    if key not in data["chargers"]:
        raise BookError("no charger %r, add it first" % name)
    return key


def cmd_charger(data, args):
    key = slug(args.name)
    if key in data["chargers"]:
        raise BookError("charger %r already exists" % key)
    data["chargers"][key] = {
        "name": args.name,
        "site": args.site or "",
        "note": args.note or "",
    }
    print("charger %s: %s%s" % (key, args.name, ", %s" % args.site if args.site else ""))


def cmd_stop(data, args):
    key = find_charger(data, args.charger)
    minutes = parse_minutes(args.minutes, "minutes")
    if minutes <= 0:
        raise BookError("minutes must be more than zero")
    queue = parse_minutes(args.queue, "queue") if args.queue is not None else 0
    kwh = parse_kwh(args.kwh)
    cost = parse_amount(args.cost)
    stop_id = "s%d" % data["next_stop"]
    data["next_stop"] += 1
    data["stops"].append({
        "id": stop_id,
        "charger": key,
        "date": parse_date(args.on).isoformat(),
        "queue": queue,
        "minutes": minutes,
        "kwh": kwh,
        "cost": cost,
    })
    kw = fmt_kw(kwh, minutes)
    print("stop %s at %s on %s: %s in %d min (%s kW), %s"
          % (stop_id, key, data["stops"][-1]["date"], fmt_kwh(kwh), minutes, kw,
             fmt_amount(cost)))


def cmd_report(data, args):
    start = parse_date(args.from_)
    end = parse_date(args.to)
    if end < start:
        raise BookError("--to %s is before --from %s" % (end.isoformat(), start.isoformat()))
    min_kw = Decimal(args.min_kw) if args.min_kw is not None else Decimal("10")
    if min_kw < 0:
        raise BookError("min-kw must be zero or more")
    wanted = slug(args.charger) if args.charger else None
    stops = [s for s in data["stops"]
             if start <= parse_date(s["date"]) <= end
             and (wanted is None or s["charger"] == wanted)]
    print("charge-book report %s to %s" % (start.isoformat(), end.isoformat()))
    print("Only what you logged is counted. These are your own stops, not live charger data.")
    if not stops:
        print("no stops in this window")
        return
    by_charger = {}
    for stop in stops:
        by_charger.setdefault(stop["charger"], []).append(stop)
    rows = []
    for key, items in by_charger.items():
        kwh = sum(s["kwh"] for s in items)
        cost = sum(s["cost"] for s in items)
        minutes = sum(s["minutes"] for s in items)
        queue = sum(s["queue"] for s in items)
        rows.append({
            "key": key,
            "charger": data["chargers"][key],
            "items": items,
            "kwh": kwh,
            "cost": cost,
            "minutes": minutes,
            "queue": queue,
            "kw": fmt_kw(kwh, minutes),
            "per_kwh": (Decimal(cost) / Decimal(kwh) * 100).quantize(
                Decimal("1"), rounding=ROUND_HALF_UP) if kwh > 0 else None,
        })
    rows.sort(key=lambda r: (-r["kwh"], r["key"]))
    print("")
    print("charger, stops, energy, average power, cost, cost per kWh, queue:")
    for row in rows:
        line = "  %s (%s): %s, %s in %d min, avg %s kW, %s" % (
            row["key"], row["charger"]["name"], stops_text(len(row["items"])),
            fmt_kwh(row["kwh"]), row["minutes"], row["kw"], fmt_amount(row["cost"]))
        if row["per_kwh"] is not None:
            line += ", Rs %d.%02d per kWh" % (row["per_kwh"] // 100, row["per_kwh"] % 100)
        if row["queue"]:
            line += ", queued %d min" % row["queue"]
        print(line)
    total_kwh = sum(r["kwh"] for r in rows)
    total_cost = sum(r["cost"] for r in rows)
    total_queue = sum(r["queue"] for r in rows)
    print("")
    total_line = "total: %s, %s, %s" % (stops_text(len(stops)), fmt_kwh(total_kwh),
                                        fmt_amount(total_cost))
    if total_kwh > 0:
        overall = (Decimal(total_cost) / Decimal(total_kwh) * 100).quantize(
            Decimal("1"), rounding=ROUND_HALF_UP)
        total_line += ", Rs %d.%02d per kWh" % (overall // 100, overall % 100)
    if total_queue:
        total_line += ", %d min queued" % total_queue
    print(total_line)
    flags = []
    for row in rows:
        if row["kw"] is not None and row["kw"] < min_kw:
            flags.append("SLOW CHARGER: %s averaged %s kW, under %s kW"
                         % (row["key"], row["kw"], min_kw))
        if row["queue"]:
            flags.append("QUEUE LOGGED: %s, %d min waiting over %s"
                         % (row["key"], row["queue"], stops_text(len(row["items"]))))
        if len(row["items"]) == 1:
            flags.append("SINGLE STOP: %s logged once, so it is not a pattern yet" % row["key"])
    if flags:
        print("")
        print("flags:")
        for flag in flags:
            print("  ! %s" % flag)


def build_parser():
    p = argparse.ArgumentParser(prog="charge_book.py",
                                description="What each EV charging stop delivered and cost.")
    p.add_argument("--file", default=DEFAULT_FILE, help="data file (default %s)" % DEFAULT_FILE)
    sub = p.add_subparsers(dest="command", required=True)

    c = sub.add_parser("charger", help="add a charger")
    c.add_argument("name")
    c.add_argument("--site")
    c.add_argument("--note")

    s = sub.add_parser("stop", help="log one charging stop")
    s.add_argument("charger")
    s.add_argument("--on", required=True, help="date YYYY-MM-DD")
    s.add_argument("--minutes", required=True, help="minutes plugged in and charging")
    s.add_argument("--kwh", required=True, help="kWh added")
    s.add_argument("--cost", required=True, help="what you paid")
    s.add_argument("--queue", help="minutes spent waiting for the charger (default 0)")

    r = sub.add_parser("report", help="per-charger power, cost and queue")
    r.add_argument("--from", dest="from_", required=True, help="start date YYYY-MM-DD")
    r.add_argument("--to", required=True, help="end date YYYY-MM-DD")
    r.add_argument("--min-kw", help="flag a charger below this average power (default 10)")
    r.add_argument("charger", nargs="?", help="only this charger")
    return p


HANDLERS = {
    "charger": cmd_charger,
    "stop": cmd_stop,
    "report": cmd_report,
}


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        data = load(args.file)
        HANDLERS[args.command](data, args)
        if args.command in ("charger", "stop"):
            save(args.file, data)
    except BookError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

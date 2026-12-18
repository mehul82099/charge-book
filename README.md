# charge-book

A charger's rating is not what your car got. This keeps each charging stop
(minutes waiting, minutes charging, kWh added, what you paid) and reports per
charger the average power it really gave you, the cost per kWh, the queue time,
and flags for a charger well below its rating on your car and for any queue at
all. So the next stop is planned on your own numbers.

Zero dependencies. Python 3.9+. Single file. Data lives in one JSON store
written with atomic replace.

## The itch

Razorpay's [Fix My Itch](https://razorpay.com/m/fix-my-itch/) initiative
lists (Transportation category, itch score 79.5, verified on the live page on
2026-12-18):

> Why can't EV drivers see real-time charger availability?

That list is AI-curated from crowdsourced problems; inclusion is not proof of
market demand. This repo is one small take on one entry. It cannot see a
charger's live status and does not map anything. It keeps what happened at the
stops you made, which is the part a driver can actually measure: did the
charger deliver, how long did you wait, and what did the energy cost.

## What exists already

A dated look at the landscape (2026-12-18): finding a charger is a crowded
category. A web search that day surfaced Tata Power EZ Charge, PlugShare's
India map, app roundups from ChargeBuddy, NDTV and DriveSpark, and a Cars24
guide to locations and costs. The same search surfaced real-world charging
speed tests and owner reports (evelectree's comparisons and charging-curve
articles, Autocar India, a Team-BHP thread). By their titles these are
networks, maps, app lists and one-off tests. None of them was installed or
tested for this note, so this repo does not compare features. It makes no
uniqueness claim. It differs only in scope, as far as their descriptions go:
free, offline, one file, no account, no map, no live data, and it keeps your
own stops per charger so a pattern over weeks is visible.

## Install

Python 3.9 or newer. No dependencies, nothing to install:

```
curl -O https://raw.githubusercontent.com/mehul82099/charge-book/main/charge_book.py
python3 charge_book.py --help
```

## Commands

Use `--file PATH` before the command to pick the store (default
`charge-book.json` in the current folder). The store is created by the first
command that writes.

| Command | What it does |
|---|---|
| `charger NAME [--site S] [--note T]` | add a charger; the id is the name in lowercase with dashes |
| `stop CHARGER --on D --minutes N --kwh K --cost AMT [--queue M]` | log one charging stop; prints `s1`, `s2`, ... |
| `report --from D --to D [--min-kw N] [CHARGER]` | per-charger power, cost and queue; read-only |

Rules, all explicit:

- `--minutes` is the time plugged in and charging, not the time you were at the
  site. `--queue` is the separate time spent waiting; it defaults to 0.
- kWh is stored to hundredths of a kWh, cost to the paisa. A stop with zero
  charging minutes is rejected.
- Average power per charger = total kWh x 60 / total charging minutes, shown to
  one decimal. That is the power your car actually took, not the charger's
  rating.
- Cost per kWh per charger = total cost / total kWh, rounded to the paisa.
- SLOW CHARGER: average power below `--min-kw` (default 10 kW).
- QUEUE LOGGED: any waiting time at that charger.
- SINGLE STOP: only one stop there, so it is not a pattern yet.
- Chargers are ordered by total energy, highest first. Stops dated outside the
  window are left out. The tool never reads the clock.

## A run

Quoted arguments are shown as typed in a shell; the output is verbatim from a
real run (error text goes to stderr and is shown after the command).

```
$ python3 charge_book.py charger "Highway Plaza" --site "NH-48, before Manesar"
charger highway-plaza: Highway Plaza, NH-48, before Manesar
$ python3 charge_book.py stop "Highway Plaza" --on 2026-12-08 --minutes 30 --kwh 20 --cost 400
stop s1 at highway-plaza on 2026-12-08: 20.00 kWh in 30 min (40.0 kW), Rs 400.00
$ python3 charge_book.py stop "Highway Plaza" --on 2026-12-14 --minutes 25 --kwh 16 --cost 330
stop s2 at highway-plaza on 2026-12-14: 16.00 kWh in 25 min (38.4 kW), Rs 330.00
$ python3 charge_book.py charger "Mall basement" --site "DLF Cyber Hub"
charger mall-basement: Mall basement, DLF Cyber Hub
$ python3 charge_book.py stop "Mall basement" --on 2026-12-10 --minutes 90 --kwh 9 --cost 180 --queue 20
stop s3 at mall-basement on 2026-12-10: 9.00 kWh in 90 min (6.0 kW), Rs 180.00
$ python3 charge_book.py charger "Office tower" --site "Sector 44"
charger office-tower: Office tower, Sector 44
$ python3 charge_book.py stop "Office tower" --on 2026-12-12 --minutes 60 --kwh 30 --cost 450
stop s4 at office-tower on 2026-12-12: 30.00 kWh in 60 min (30.0 kW), Rs 450.00
$ python3 charge_book.py report --from 2026-12-01 --to 2026-12-15
charge-book report 2026-12-01 to 2026-12-15
Only what you logged is counted. These are your own stops, not live charger data.

charger, stops, energy, average power, cost, cost per kWh, queue:
  highway-plaza (Highway Plaza): 2 stops, 36.00 kWh in 55 min, avg 39.3 kW, Rs 730.00, Rs 20.28 per kWh
  office-tower (Office tower): 1 stop, 30.00 kWh in 60 min, avg 30.0 kW, Rs 450.00, Rs 15.00 per kWh
  mall-basement (Mall basement): 1 stop, 9.00 kWh in 90 min, avg 6.0 kW, Rs 180.00, Rs 20.00 per kWh, queued 20 min

total: 4 stops, 75.00 kWh, Rs 1360.00, Rs 18.13 per kWh, 20 min queued

flags:
  ! SINGLE STOP: office-tower logged once, so it is not a pattern yet
  ! SLOW CHARGER: mall-basement averaged 6.0 kW, under 10 kW
  ! QUEUE LOGGED: mall-basement, 20 min waiting over 1 stop
  ! SINGLE STOP: mall-basement logged once, so it is not a pattern yet
$ python3 charge_book.py stop "Mall basement" --on 2026-12-16 --minutes 0 --kwh 5 --cost 100
error: minutes must be more than zero
```

The last command exits with code 2.

## Limits

- It records what you type. It does not read the car, the charger or the bill,
  and it has no live availability.
- Average power is energy over charging minutes. It hides the charging curve: a
  session that tapers at the end looks slower than it started.
- A slow session can be the car's limit, the charger's, the cable's or the
  battery being cold or full. The flag says "slow on your car", not "broken".
- Queue time is what you noted, not measured.
- Amounts are in rupees, kept as integer paise. No GST, no invoices.
- Single user, one local file. No sync, no backups, no encryption. Charger
  names, sites and notes are stored in plain text in the JSON file.
- Durability is limited to this: the store is written to a temp file and
  swapped in with an atomic replace, so a failed write leaves the old store in
  place. This is tested. Nothing more is claimed.

## Tests

```
python -m unittest -v
```

25 tests, standard library only, no clock or timezone dependence. CI runs on
ubuntu-24.04 and windows-latest with Python 3.9 and 3.13.

## License

MIT. See LICENSE.

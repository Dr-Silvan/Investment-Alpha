"""Daily medium-term research job, started in the background by auto_notify.

1. forward record of observation-grade candidates (forward.py, SEC Form 4);
2. S7/S8 snapshots (snapshots.py, Yahoo).
Each step is independent; a failure is logged and the next step still runs.
Log: <root>/data/midterm_daily.log
"""
import argparse
import traceback
from datetime import date, datetime, timezone
from pathlib import Path

from . import forward, snapshots


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument('--root', required=True)
    a.add_argument('--session', default=date.today().isoformat())
    x = a.parse_args(argv)
    log = Path(x.root) / 'data' / 'midterm_daily.log'
    log.parent.mkdir(parents=True, exist_ok=True)

    def note(msg):
        with open(log, 'a') as f:
            f.write(f'{datetime.now(timezone.utc).isoformat(timespec="seconds")} {x.session} {msg}\n')

    for name, step in (('forward', lambda: forward.run(x.root, x.session)),
                       ('snapshots', lambda: snapshots.collect(x.root, x.session))):
        try:
            note(f'{name} ok {step()}')
        except Exception:
            note(f'{name} error {traceback.format_exc(limit=2)!r}')


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Adds ir_light (was the headset's IR light on or off during each take) to sessions recorded before the app logged
it itself (before update 7, Dec 19). Takes the Frame's journal as exported by

    journalctl --user -o json SYSLOG_IDENTIFIER=XRService --since 2026-12-19 > xrservice-ir.json

(same boot as the recordings: take times are CLOCK_MONOTONIC) and session folders; writes ir.csv and the manifest's
poses[].ir_light / rejected[].ir_light, and prints one line per take. --dry-run changes nothing."""
import argparse, json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import record_shots as rs  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--journal", required=True, help="journalctl -o json export of XRService")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("sessions", nargs="+")
    a = ap.parse_args(argv)
    events = rs.ir_parse(open(a.journal).read())
    if not events:
        sys.exit("no XRService IR lines in " + a.journal)
    for sdir in a.sessions:
        mp = os.path.join(sdir, "manifest.json")
        try:
            man = json.load(open(mp))
        except (OSError, ValueError) as e:
            print(f"{sdir}: skipped ({e})")
            continue
        if a.dry_run:
            man = json.loads(json.dumps(man))
        log = rs.IrLog(sdir, journal=lambda *_: events)
        if a.dry_run:
            log.path = os.devnull
        n = log.close(man)
        for key in ("poses", "rejected"):
            for p in man.get(key) or ():
                print(f"{os.path.basename(os.path.normpath(sdir))} {p.get('id')}{' (rejected)' if key == 'rejected' else ''}:"
                      f" {p.get('ir_light') or 'unknown'}")
        if not a.dry_run and n:
            rs.rp.write_manifest(sdir, man)
    return 0


if __name__ == "__main__":
    sys.exit(main())

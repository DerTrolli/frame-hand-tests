"""Own --every per session: 'REGEX=N;REGEX=N' on the session name, first match wins, other sessions use the default."""
import re


def parse_every_map(text):
    out = []
    for part in (text or "").split(";"):
        if part.strip():
            rx, _, n = part.rpartition("=")
            out.append((re.compile(rx), max(1, int(n))))
    return out


def every_for(session, every, every_map):
    for rx, n in every_map or []:
        if rx.search(session):
            return n
    return every

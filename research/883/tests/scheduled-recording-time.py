"""Reproduce the calendar edge cases a scheduler UI must distinguish."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

PRAGUE = ZoneInfo("Europe/Prague")


def utc_candidates(local, zone):
    candidates = set()
    for occurrence in (0, 1):
        instant = local.replace(tzinfo=zone, fold=occurrence).astimezone(timezone.utc)
        if instant.astimezone(zone).replace(tzinfo=None) == local:
            candidates.add(instant)
    return sorted(candidates)


ordinary = utc_candidates(datetime(2027, 3, 27, 9), PRAGUE)
assert [instant.isoformat() for instant in ordinary] == ["2027-03-27T08:00:00+00:00"]
print("PASS: Prague, 27 March 2027 at 09:00 has one corresponding instant, 08:00 UTC")

spring_gap = utc_candidates(datetime(2027, 3, 28, 2, 30), PRAGUE)
assert not spring_gap
print("PASS: Prague, 28 March 2027 at 02:30 does not occur")

fall_overlap = utc_candidates(datetime(2027, 10, 31, 2, 30), PRAGUE)
assert [instant.isoformat() for instant in fall_overlap] == [
    "2027-10-31T00:30:00+00:00",
    "2027-10-31T01:30:00+00:00",
]
print("PASS: Prague, 31 October 2027 at 02:30 has two instants, 00:30 and 01:30 UTC")

next_fixed = (ordinary[0] + timedelta(days=1)).astimezone(PRAGUE)
next_calendar = utc_candidates(datetime(2027, 3, 28, 9), PRAGUE)
assert next_fixed.hour == 10 and next_calendar[0].hour == 7
assert next_fixed.astimezone(timezone.utc) - next_calendar[0] == timedelta(hours=1)
print("PASS: fixed 24-hour recurrence produces 10:00 locally after the shift; calendar recurrence stays at 09:00")

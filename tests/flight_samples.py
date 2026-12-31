"""Synthetic pilot and independent observer streams. Times are multiples of a 3 ms tick."""

MS = 1_000_000
CAMERAS = ("d455", "d455_color")


def flight_events(*, rendered=True):
    """One second at rest, a three-second hover, then a landing.

    The estimator and ground truth deliberately use different origins.
    The final rest sample is 15 mm below the first. Wall time runs at half
    simulated time, and each camera captures between state observations.
    """
    events = []

    def add(ms, source, **fields):
        events.append(dict(schema=1, source=source, sim_ns=ms * MS, **fields))

    def state(ms, down, *, north=0.0, east=0.0, landed=False):
        add(ms, "observer", kind="state", vehicle="x650",
            landed_state="Landed" if landed else "Flying",
            position_ned_m=[north, east, down], estimated_ned_m=[north + 4, east - 2, down - 9],
            orientation_wxyz=[1.0, 0.0, 0.0, 0.0], velocity_ned_m_s=[0.0, 0.0, 0.0])

    def command(begin, end, name, **args):
        add(begin, "pilot", command=name, phase="request", args=args)
        add(end, "pilot", command=name, phase="result", ok=True)

    for ms in range(0, 1000, 201):
        state(ms, 8.985, landed=True)
    state(1005, 9.0, landed=True)
    command(1020, 1035, "enableApiControl", is_enabled=True)
    command(1050, 1065, "armDisarm", arm=True)
    command(1080, 1605, "takeoffAsync", timeout_sec=45)
    state(1200, 8.75)
    state(1350, 8.5)
    state(1500, 8.25)
    command(1620, 1647, "hoverAsync")
    for i in range(21):
        state(1650 + 150 * i, 8.0 - 0.025 * i, north=2.0 + i / 20)
    command(4701, 5040, "landAsync", timeout_sec=60)
    state(4860, 8.5)
    state(5010, 9.125, landed=True)
    command(5055, 5070, "armDisarm", arm=False)
    command(5085, 5100, "enableApiControl", is_enabled=False)

    if rendered:
        for ms in (300, 702, 2010, 4110):
            for offset, name in enumerate(CAMERAS):
                capture = ms + offset * 3
                add(capture + 6, "observer", kind="frame", vehicle="x650", camera=name,
                    time_stamp=capture * MS, width=2, height=1, valid=True)

    events.sort(key=lambda e: e["sim_ns"])
    for seq, event in enumerate(events):
        event.update(seq=seq, run_id="sample", wall_ms=event["sim_ns"] // (2 * MS))
    return events


def states(events):
    return [e for e in events if e.get("kind") == "state"]


def frames(events, camera):
    return [e for e in events if e.get("camera") == camera]


def commands(events):
    return [e for e in events if e["source"] == "pilot"]

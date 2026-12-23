import math
import os
import re
import shutil
from contextlib import contextmanager


HEX_COLOR_RE = re.compile(r"^#?[0-9A-Fa-f]{6}$")


def make_fixture_telemetry() -> dict:
    """Return a deterministic valid telemetry dataset matching SPEC Section 4.1."""
    num_track_pts = 200
    track = []
    for i in range(num_track_pts):
        theta = (2.0 * math.pi * i) / num_track_pts
        x = round(1200.0 * math.cos(theta) + 250.0 * math.cos(2.0 * theta), 2)
        y = round(800.0 * math.sin(theta) + 150.0 * math.sin(3.0 * theta), 2)
        if x == 0.0 and y == 0.0:
            x = 1.0
        track.append([x, y])

    drivers = {
        "4": {"code": "NOR", "name": "Norris", "team": "McLaren", "color": "FF8000"},
        "1": {"code": "VER", "name": "Verstappen", "team": "Red Bull Racing", "color": "3671C6"},
        "16": {"code": "LEC", "name": "Leclerc", "team": "Ferrari", "color": "E80020"},
        "44": {"code": "HAM", "name": "Hamilton", "team": "Ferrari", "color": "27F4D2"},
    }

    order_a = ["4", "1", "16", "44"]
    order_b = ["1", "4", "16", "44"]
    base_d = {"4": 0.08, "1": 0.06, "16": 0.04, "44": 0.02}

    frames = []
    for t in range(40):
        order = order_b if t >= 12 else order_a
        sc_active = 20 <= t <= 22
        flag = "Y" if sc_active else "green"
        cars = []
        for rank, drv_num in enumerate(order):
            raw_progress = base_d[drv_num] + t * 0.025 + (0.015 if drv_num == "1" and t >= 10 else 0.0)
            lap = 1 + int(raw_progress)
            d = round(raw_progress % 1.0, 4)
            if d >= 1.0:
                d = 0.0
            cars.append(
                {
                    "n": drv_num,
                    "d": d,
                    "lap": lap,
                    "drs": 1 if (rank > 0 and not sc_active and t % 5 == 0) else 0,
                    "pos": rank + 1,
                }
            )
        frames.append({"t": t, "flag": flag, "sc": sc_active, "cars": cars})

    return {
        "race": {
            "name": "Singapore Grand Prix",
            "round": 17,
            "year": 2026,
            "track": "Marina Bay",
            "country": "Singapore",
            "file": "2026/singapore.json",
        },
        "drivers": drivers,
        "track": track,
        "frames": frames,
    }


def validate_telemetry_schema(data: dict) -> None:
    """Assert that a telemetry dict conforms to SPEC Section 4.1."""
    if not isinstance(data, dict):
        raise AssertionError("Top-level JSON must be an object")

    for key in ("race", "drivers", "track", "frames"):
        if key not in data:
            raise AssertionError(f"Missing top-level key: {key}")

    race = data["race"]
    if not isinstance(race, dict):
        raise AssertionError("'race' must be an object")
    for str_key in ("name", "track", "country", "file"):
        val = race.get(str_key)
        if not isinstance(val, str) or not val.strip():
            raise AssertionError(f"'race.{str_key}' must be a non-empty string, got {val!r}")
    if not isinstance(race.get("round"), int) or isinstance(race.get("round"), bool) or race["round"] < 1:
        raise AssertionError(f"'race.round' must be an int >= 1, got {race.get('round')!r}")
    if not isinstance(race.get("year"), int) or isinstance(race.get("year"), bool) or race["year"] < 1950:
        raise AssertionError(f"'race.year' must be an int >= 1950, got {race.get('year')!r}")

    drivers = data["drivers"]
    if not isinstance(drivers, dict) or not drivers:
        raise AssertionError("'drivers' must be a non-empty object")
    for drv_num, info in drivers.items():
        if not isinstance(drv_num, str) or not drv_num.strip():
            raise AssertionError(f"Driver key must be non-empty string, got {drv_num!r}")
        if not isinstance(info, dict):
            raise AssertionError(f"Driver {drv_num} entry must be an object")
        code = info.get("code")
        if not isinstance(code, str) or len(code) != 3 or not code.isupper():
            raise AssertionError(f"Driver {drv_num} 'code' must be 3-letter uppercase, got {code!r}")
        for str_key in ("name", "team"):
            val = info.get(str_key)
            if not isinstance(val, str) or not val.strip():
                raise AssertionError(f"Driver {drv_num} '{str_key}' must be non-empty string, got {val!r}")
        color = info.get("color")
        if not isinstance(color, str) or not HEX_COLOR_RE.match(color):
            raise AssertionError(f"Driver {drv_num} 'color' must be 6-char hex, got {color!r}")

    track = data["track"]
    if not isinstance(track, list) or len(track) <= 100:
        raise AssertionError(f"'track' must have > 100 points, got {len(track) if isinstance(track, list) else type(track)}")
    non_zero = 0
    arc_length = 0.0
    prev_pt = None
    for idx, pt in enumerate(track):
        if not isinstance(pt, list) or len(pt) != 2:
            raise AssertionError(f"Track point {idx} must be [x, y], got {pt!r}")
        x, y = pt[0], pt[1]
        if not isinstance(x, (int, float)) or not isinstance(y, (int, float)) or not (math.isfinite(x) and math.isfinite(y)):
            raise AssertionError(f"Track point {idx} has non-finite coordinates: {pt!r}")
        if x != 0.0 or y != 0.0:
            non_zero += 1
        if prev_pt is not None:
            arc_length += math.hypot(x - prev_pt[0], y - prev_pt[1])
        prev_pt = (x, y)
    if prev_pt is not None:
        arc_length += math.hypot(track[0][0] - prev_pt[0], track[0][1] - prev_pt[1])
    if non_zero <= 100:
        raise AssertionError(f"'track' must have > 100 non-zero points, got {non_zero}")
    if arc_length <= 0.0:
        raise AssertionError(f"'track' closed-loop arc length must be > 0, got {arc_length}")

    frames = data["frames"]
    if not isinstance(frames, list) or not frames:
        raise AssertionError("'frames' must be a non-empty list")
    prev_t = -1
    for idx, frame in enumerate(frames):
        if not isinstance(frame, dict):
            raise AssertionError(f"Frame {idx} must be an object")
        t = frame.get("t")
        if not isinstance(t, int) or isinstance(t, bool) or t < 0:
            raise AssertionError(f"Frame {idx} 't' must be int >= 0, got {t!r}")
        if t <= prev_t:
            raise AssertionError(f"Frame {idx} 't'={t} is not strictly increasing (prev={prev_t})")
        prev_t = t

        flag = frame.get("flag")
        if not isinstance(flag, str) or not flag:
            raise AssertionError(f"Frame {idx} 'flag' must be non-empty string, got {flag!r}")
        sc = frame.get("sc")
        if not isinstance(sc, bool):
            raise AssertionError(f"Frame {idx} 'sc' must be bool, got {sc!r}")

        cars = frame.get("cars")
        if not isinstance(cars, list) or not cars:
            raise AssertionError(f"Frame {idx} 'cars' must be a non-empty list")
        positions = []
        for car in cars:
            if not isinstance(car, dict):
                raise AssertionError(f"Frame {idx} car must be an object")
            n = car.get("n")
            if not isinstance(n, str) or n not in drivers:
                raise AssertionError(f"Frame {idx} car 'n'={n!r} missing from drivers")
            d = car.get("d")
            if not isinstance(d, (int, float)) or isinstance(d, bool) or not (0.0 <= float(d) < 1.0):
                raise AssertionError(f"Frame {idx} car {n} 'd' must be in [0.0, 1.0), got {d!r}")
            lap = car.get("lap")
            if not isinstance(lap, int) or isinstance(lap, bool) or lap < 1:
                raise AssertionError(f"Frame {idx} car {n} 'lap' must be int >= 1, got {lap!r}")
            drs = car.get("drs")
            if drs not in (0, 1) or isinstance(drs, bool):
                raise AssertionError(f"Frame {idx} car {n} 'drs' must be 0 or 1, got {drs!r}")
            pos = car.get("pos")
            if not isinstance(pos, int) or isinstance(pos, bool) or pos < 1:
                raise AssertionError(f"Frame {idx} car {n} 'pos' must be int >= 1, got {pos!r}")
            positions.append(pos)

        expected_positions = list(range(1, len(cars) + 1))
        if sorted(positions) != expected_positions:
            raise AssertionError(
                f"Frame {idx} 'pos' values must be unique contiguous 1..{len(cars)}, got {sorted(positions)}"
            )


@contextmanager
def temporary_resources_json(repo_root: str, dataset_path: str, target_filename: str = "test_dataset.json"):
    """Temporarily replace F1/Resources/*.json with dataset_path and restore all originals on exit."""
    resources_dir = os.path.join(repo_root, "F1", "Resources")
    backup_dir = os.path.join(repo_root, f".tmp_resources_backup_{os.getpid()}")
    os.makedirs(backup_dir, exist_ok=True)
    moved_originals = []
    target_path = os.path.join(resources_dir, target_filename)

    try:
        for entry in os.listdir(resources_dir):
            if entry.endswith(".json"):
                src = os.path.join(resources_dir, entry)
                dst = os.path.join(backup_dir, entry)
                shutil.move(src, dst)
                moved_originals.append((dst, src))

        shutil.copy2(dataset_path, target_path)
        yield target_path
    finally:
        if os.path.exists(target_path):
            os.remove(target_path)
        for entry in os.listdir(resources_dir):
            if entry.endswith(".json"):
                os.remove(os.path.join(resources_dir, entry))
        for dst, src in moved_originals:
            if os.path.exists(dst):
                shutil.move(dst, src)
        shutil.rmtree(backup_dir, ignore_errors=True)

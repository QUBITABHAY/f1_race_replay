from collections import Counter
import glob
import json
import os

import fastf1

from fetch_f1_data import (
    _OpenF1Client,
    _extract_event_meta,
    _extract_grid_positions,
    _fmt_drv_num,
    _resolve_openf1_session,
)


def _fastf1_allowed_leaders(session) -> tuple[set[str], str] | None:
    if session is None or getattr(session, "_laps", None) is None:
        return None
    try:
        laps = session.laps
        if laps is None or laps.empty or "Position" not in laps.columns:
            return None
        pick = laps.pick_drivers if hasattr(laps, "pick_drivers") else laps.pick_driver
        allowed = {
            str(driver)
            for driver in session.drivers
            if (drv_laps := pick(driver)) is not None and not drv_laps.empty and (drv_laps["Position"] == 1).any()
        }
        for drv_num, grid_pos in _extract_grid_positions(session).items():
            if grid_pos == 1:
                allowed.add(drv_num)
        return (allowed, "FastF1") if allowed else None
    except Exception:
        return None


def _openf1_allowed_leaders(year: int, event_name: str, session) -> tuple[set[str], str] | None:
    client = _OpenF1Client()
    try:
        _, _, race_session = _resolve_openf1_session(client, year, event_name, _extract_event_meta(session))
        session_key = int(race_session["session_key"])
        pos_raw = client.get_json(f"position?session_key={session_key}", allow_404=True)
        allowed = {
            _fmt_drv_num(entry["driver_number"])
            for entry in (pos_raw if isinstance(pos_raw, list) else [])
            if entry.get("driver_number") is not None and entry.get("position") is not None and int(entry["position"]) == 1
        }
        for drv_num, grid_pos in _extract_grid_positions(session).items():
            if grid_pos == 1:
                allowed.add(drv_num)
        return (allowed, "OpenF1") if allowed else None
    finally:
        client.close()


def validate_all() -> None:
    fastf1.Cache.enable_cache("cache")
    json_files = sorted(glob.glob("F1/Resources/*.json"))
    if not json_files:
        print("No JSON track files found in F1/Resources/")
        return

    print(f"Found {len(json_files)} track dataset(s) for validation.")
    for path in json_files:
        filename = os.path.basename(path)
        print("\n==========================================")
        print(f"Validating {filename}...")
        print("==========================================")

        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as exc:
            print(f"Error: Failed to read {filename}: {exc}")
            continue

        race_meta = data.get("race", {})
        year = race_meta.get("year")
        full_name = race_meta.get("name", "")
        if not year or not full_name:
            print(f"Skipping {filename}: missing 'year' or 'name' metadata in race block")
            continue

        event_name = full_name.replace("Grand Prix", "").strip()
        leaders = [
            str(leader)
            for frame in data.get("frames", [])
            if (leader := next((c["n"] for c in frame.get("cars", []) if c.get("pos") == 1), None)) is not None
        ]
        if not leaders:
            print(f"Warning: No frames or leading cars found in {filename}")
            continue
        leader_counts = Counter(leaders)

        session = None
        try:
            print(f"Loading FastF1 telemetry for {year} {event_name}...")
            session = fastf1.get_session(int(year), event_name, "R")
            session.load(telemetry=False, laps=True, weather=False)
        except Exception as exc:
            print(f"FastF1 load incomplete for {year} {event_name}: {exc}")

        result = _fastf1_allowed_leaders(session)
        if result is None:
            print("FastF1 lap positions unavailable; falling back to OpenF1 API...")
            try:
                result = _openf1_allowed_leaders(int(year), event_name, session)
            except Exception as exc:
                print(f"Error: Could not validate {year} {event_name} via OpenF1: {exc}")
                continue

        if result is None:
            print(f"Error: No leader position data available for {year} {event_name}.")
            continue

        allowed, source = result
        unexpected = sorted(set(leader_counts.keys()) - allowed)
        print(f"\nResults for {year} {event_name} (source: {source}):")
        print(f"  Total playback frames: {len(data.get('frames', []))}")
        print(f"  Telemetry lap leaders (driver # -> frame count): {dict(leader_counts)}")
        print(f"  Allowed leaders (led at least one lap or started on pole): {sorted(allowed)}")

        if unexpected:
            print(f"  [WARNING] Unexpected leaders detected in telemetry: {unexpected}")
        else:
            print("  [SUCCESS] All telemetry leaders matched official records!")


if __name__ == "__main__":
    validate_all()

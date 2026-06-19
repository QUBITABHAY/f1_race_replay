import json
import glob
import os
from collections import Counter
import fastf1

# Enable caching to optimize API lookups
fastf1.Cache.enable_cache('cache')

# Scan for any JSON files in F1/Resources
json_files = glob.glob('F1/Resources/*.json')

if not json_files:
    print("No JSON track files found in F1/Resources/")
    exit(0)

print(f"Found {len(json_files)} track dataset(s) for validation.")

for path in sorted(json_files):
    filename = os.path.basename(path)
    print(f"\n==========================================")
    print(f"Validating {filename}...")
    print(f"==========================================")
    
    try:
        with open(path, 'r', encoding='utf-8') as f:
            data = json.load(f)
    except Exception as e:
        print(f"Error: Failed to read {filename}: {e}")
        continue

    race_meta = data.get('race', {})
    year = race_meta.get('year')
    full_name = race_meta.get('name', '')
    
    if not year or not full_name:
        print(f"Skipping {filename}: missing 'year' or 'name' metadata in race block")
        continue

    # Extract event name for FastF1, e.g. "Canadian Grand Prix" -> "Canadian"
    event_name = full_name.replace("Grand Prix", "").strip()

    leaders = []
    for frame in data.get('frames', []):
        leader = next((c['n'] for c in frame.get('cars', []) if c.get('pos') == 1), None)
        if leader is not None:
            leaders.append(str(leader))

    if not leaders:
        print(f"Warning: No frames or leading cars found in {filename}")
        continue

    leader_counts = Counter(leaders)

    try:
        print(f"Loading FastF1 telemetry for {year} {event_name}...")
        session = fastf1.get_session(int(year), event_name, 'R')
        session.load(telemetry=False, laps=True, weather=False)
    except Exception as e:
        print(f"Error: Could not load FastF1 session for {year} {event_name}: {e}")
        continue

    lap_leaders = set()
    for driver in session.drivers:
        laps = session.laps.pick_driver(driver)
        if len(laps) > 0 and 'Position' in laps.columns and (laps['Position'] == 1).any():
            lap_leaders.add(str(driver))

    # Grid pole-sitter is also allowed (e.g., at frame 0/start)
    pole_rows = session.results[session.results['GridPosition'] == 1]
    pole_driver = str(pole_rows.iloc[0]['DriverNumber']) if len(pole_rows) else None

    allowed = set(lap_leaders)
    if pole_driver is not None:
        allowed.add(pole_driver)

    unexpected = sorted(set(leader_counts.keys()) - allowed)
    print(f"\nResults for {year} {event_name}:")
    print(f"  Total playback frames: {len(data.get('frames', []))}")
    print(f"  Telemetry lap leaders (driver # -> frame count): {dict(leader_counts)}")
    print(f"  Allowed leaders (led at least one lap or started on pole): {sorted(allowed)}")
    
    if unexpected:
        print(f"  [WARNING] Unexpected leaders detected in telemetry: {unexpected}")
    else:
        print(f"  [SUCCESS] All telemetry leaders matched official records!")

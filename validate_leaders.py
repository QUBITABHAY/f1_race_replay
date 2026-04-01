import json
from collections import Counter

import fastf1


fastf1.Cache.enable_cache('cache')

RACES = [
    (2024, 'Monaco', 'F1/Resources/monaco_2024.json'),
    (2024, 'Monza', 'F1/Resources/monza_2024.json'),
    (2024, 'Singapore', 'F1/Resources/singapore_2024.json'),
    (2025, 'Monza', 'F1/Resources/monza_2025.json'),
    (2026, 'China', 'F1/Resources/china_2026.json'),
    (2026, 'Suzuka', 'F1/Resources/suzuka_2026.json'),
]

for year, race, path in RACES:
    with open(path) as f:
        data = json.load(f)

    leaders = []
    for frame in data.get('frames', []):
        leader = next((c['n'] for c in frame.get('cars', []) if c.get('pos') == 1), None)
        if leader is not None:
            leaders.append(str(leader))

    leader_counts = Counter(leaders)

    session = fastf1.get_session(year, race, 'R')
    session.load(telemetry=False, laps=True, weather=False)

    lap_leaders = set()
    for driver in session.drivers:
        laps = session.laps.pick_driver(driver)
        if len(laps) > 0 and 'Position' in laps.columns and (laps['Position'] == 1).any():
            lap_leaders.add(str(driver))

    pole_rows = session.results[session.results['GridPosition'] == 1]
    pole_driver = str(pole_rows.iloc[0]['DriverNumber']) if len(pole_rows) else None

    allowed = set(lap_leaders)
    if pole_driver is not None:
        allowed.add(pole_driver)

    unexpected = sorted(set(leader_counts.keys()) - allowed)
    print(f"{year} {race}: unique_leaders={sorted(leader_counts.keys())} unexpected={unexpected}")

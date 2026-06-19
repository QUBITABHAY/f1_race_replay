import fastf1
import json
import pandas as pd
import numpy as np
import os
import argparse

def fetch_race(year, race_name, output_file):
    print(f"Loading {year} {race_name}...")
    
    # Setup cache
    cache_dir = 'cache'
    if not os.path.exists(cache_dir):
        os.makedirs(cache_dir)
    fastf1.Cache.enable_cache(cache_dir)

    session = fastf1.get_session(year, race_name, 'R')
    session.load(telemetry=True, laps=True, weather=False)

    # 1. Race Metadata
    race_info = {
        "name": session.event['EventName'],
        "round": int(session.event['RoundNumber']),
        "year": int(year),
        "track": session.event['Location'],
        "country": session.event['Country'],
        "file": f"{year}/{race_name.lower().replace(' ', '_')}.json"
    }

    # 2. Driver Metadata
    drivers_map = {}
    for drv_code in session.results['Abbreviation']:
        row = session.results.loc[session.results['Abbreviation'] == drv_code].iloc[0]
        if pd.isna(row['DriverNumber']): continue
        
        drivers_map[str(row['DriverNumber'])] = {
            "code": str(drv_code),
            "name": str(row['FullName']).split()[-1], # Last Name
            "team": str(row['TeamName']),
            "color": str(row['TeamColor']) if isinstance(row['TeamColor'], str) and row['TeamColor'] else "FFFFFF"
        }

    # 3. Track Layout
    # Try to pick the fastest lap, and if get_telemetry() or get_pos_data() fails, fall back to other fast laps
    laps_sorted = session.laps.sort_values(by='LapTime')
    pos_data = None
    track_pts = None
    track_len = None
    
    for _, lap in laps_sorted.iterrows():
        try:
            pos_data = lap.get_pos_data()
            if pos_data is None or pos_data.empty:
                continue
            track_pts = [[float(r['X']), float(r['Y'])] for _, r in pos_data.iterrows()]
            track_len = lap.get_telemetry()['Distance'].max()
            non_zero_pts = sum(1 for p in track_pts if p[0] != 0.0 or p[1] != 0.0)
            if track_len > 0 and len(track_pts) > 100 and non_zero_pts > 100:
                print(f"Successfully got track layout from driver {lap['Driver']} Lap {lap['LapNumber']}")
                break
        except Exception as e:
            # Silence and try next lap
            continue
            
    if track_len is None or track_pts is None:
        raise ValueError("Could not find any lap with valid telemetry/position data to build track layout.")

    # 4. Frames Data
    # Measure from start of first lap to end of last lap
    start_time = session.laps['LapStartTime'].min()
    end_time = session.laps['Time'].max()
    total_seconds = int((end_time - start_time).total_seconds())
    
    frames = []
    driver_telemetry = {}
    grid_positions = {}
    for _, row in session.results.iterrows():
        if pd.isna(row.get('DriverNumber')):
            continue
        if pd.isna(row.get('GridPosition')):
            continue
        grid_positions[str(row['DriverNumber'])] = int(row['GridPosition'])
    
    print(f"Pre-processing {len(drivers_map)} drivers...")
    for drv_num in drivers_map.keys():
        try:
            drv_laps = session.laps.pick_driver(drv_num)
            tel = drv_laps.get_telemetry()

            lap_pos = drv_laps[['Time', 'Position']].dropna().copy()
            lap_pos.sort_values('Time', inplace=True)
            lap_time_index = pd.Index(lap_pos['Time'])
            lap_positions = [int(p) for p in lap_pos['Position'].tolist()]
            
            # Use absolute session time for stable nearest-timestamp lookups.
            time_col = 'SessionTime' if 'SessionTime' in tel.columns else 'Time'
            tel.set_index(time_col, inplace=True)
            tel.sort_index(inplace=True)
            
            driver_telemetry[drv_num] = {
                "tel": tel,
                "laps": drv_laps,
                "lap_time_index": lap_time_index,
                "lap_positions": lap_positions,
                "grid": grid_positions.get(drv_num)
            }
        except Exception as e:
            print(f"Driver {drv_num} skipping: {e}")
            continue

    print(f"Sampling {total_seconds}s at 1.0s intervals...")
    step = 1.0
    for s in range(0, total_seconds, int(step)):
        timestamp = pd.Timedelta(seconds=s)
        target_time = start_time + timestamp
        
        frame_cars = []
        for drv_num, data in driver_telemetry.items():
            tel = data["tel"]
            # Fast lookup of nearest row
            try:
                idx = tel.index.get_indexer([target_time], method='nearest')[0]
                row = tel.iloc[idx]
                
                # Check if time is actually close
                time_diff = abs((row.name - target_time).total_seconds())
                if time_diff > 2.0: continue
                
                # Calculate 'd' as relative position [0..1] in terms of lap progress
                # FastF1 cumulative Distance % track_len / track_len
                # This ensures cars move correctly and loop around the track
                raw_d = (float(row['Distance']) / track_len) % 1.0
                
                # Find current lap and position
                # Cross-reference target_time with laps data for accurate lap number
                drv_laps = data["laps"]
                # Find the lap where target_time is between LapStartTime and Time
                current_lap_info = drv_laps[(drv_laps['LapStartTime'] <= target_time) & (drv_laps['Time'] >= target_time)]
                
                if not current_lap_info.empty:
                    lap_num = int(current_lap_info.iloc[0]['LapNumber'])
                else:
                    # Fallback to telemetry LapNumber if available, else 1
                    lap_num = int(row['LapNumber']) if 'LapNumber' in row.index else 1
                
                frame_cars.append({
                    "n": drv_num,
                    "d": round(raw_d, 4),
                    "lap": lap_num,
                    "drs": 1 if row['DRS'] > 0 else 0,
                    "pos_hint": None,
                    # Rank by race distance completed, not just current lap distance.
                    # This avoids incorrectly placing a car at P1 near lap boundaries.
                    "race_dist": (
                        max(lap_num - 1, 0) * track_len
                        + float(row['Distance'])
                    )
                })

                # Use official timing position when available.
                lap_time_index = data["lap_time_index"]
                if len(lap_time_index) > 0:
                    pos_idx = lap_time_index.get_indexer([target_time], method='ffill')[0]
                    if pos_idx != -1:
                        frame_cars[-1]["pos_hint"] = data["lap_positions"][pos_idx]
                if frame_cars[-1]["pos_hint"] is None and data["grid"] is not None:
                    frame_cars[-1]["pos_hint"] = data["grid"]
            except:
                continue
            
        if frame_cars:
            # Prefer official timing position; use race distance as a tie-break fallback.
            sorted_cars = sorted(
                frame_cars,
                key=lambda x: (
                    x['pos_hint'] if x['pos_hint'] is not None else 999,
                    -x['race_dist']
                )
            )
            final_cars = []
            for rank, car in enumerate(sorted_cars):
                # Only keep fields needed by Swift
                final_cars.append({
                    "n": car['n'],
                    "d": car['d'],
                    "lap": car['lap'],
                    "drs": car['drs'],
                    "pos": int(car['pos_hint']) if car['pos_hint'] is not None else rank + 1
                })
            
            frames.append({
                "t": s,
                "flag": "green",
                "sc": False,
                "cars": final_cars
            })

    output = {
        "race": race_info,
        "drivers": drivers_map,
        "track": track_pts,
        "frames": frames
    }

    with open(output_file, 'w') as f:
        json.dump(output, f, indent=2)
    
    print(f"Success! {output_file} ({len(frames)} frames)")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument('--year', type=int, default=2026)
    parser.add_argument('--race', type=str, default='Canadian')
    parser.add_argument('--out', type=str, default='canadian_2026.json')
    args = parser.parse_args()
    fetch_race(args.year, args.race, args.out)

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
    fastest_lap = session.laps.pick_fastest()
    pos_data = fastest_lap.get_pos_data()
    track_pts = [[float(r['X']), float(r['Y'])] for _, r in pos_data.iterrows()]
    track_len = fastest_lap.get_telemetry()['Distance'].max()

    # 4. Frames Data
    # Measure from start of first lap to end of last lap
    start_time = session.laps['LapStartTime'].min()
    end_time = session.laps['Time'].max()
    total_seconds = int((end_time - start_time).total_seconds())
    
    frames = []
    driver_telemetry = {}
    
    print(f"Pre-processing {len(drivers_map)} drivers...")
    for drv_num in drivers_map.keys():
        try:
            drv_laps = session.laps.pick_driver(drv_num)
            tel = drv_laps.get_telemetry()
            
            # Index telemetry by time for speed
            tel.set_index('Time', inplace=True)
            tel.sort_index(inplace=True)
            
            driver_telemetry[drv_num] = {
                "tel": tel,
                "laps": drv_laps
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
                # Approximate position as their rank in distance
                
                frame_cars.append({
                    "n": drv_num,
                    "d": round(raw_d, 4),
                    "lap": int(row['LapNumber']) if 'LapNumber' in row else 1,
                    "drs": 1 if row['DRS'] > 0 else 0,
                    "dist": float(row['Distance']) # Temporary for sorting
                })
            except:
                continue
            
        if frame_cars:
            # Sort cars by total distance to determine 'pos' (leaderboard)
            sorted_cars = sorted(frame_cars, key=lambda x: x['dist'], reverse=True)
            final_cars = []
            for rank, car in enumerate(sorted_cars):
                # Only keep fields needed by Swift
                final_cars.append({
                    "n": car['n'],
                    "d": car['d'],
                    "lap": car['lap'],
                    "drs": car['drs'],
                    "pos": rank + 1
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
    parser.add_argument('--year', type=int, default=2024)
    parser.add_argument('--race', type=str, default='Monaco')
    parser.add_argument('--out', type=str, default='monaco_2024.json')
    args = parser.parse_args()
    fetch_race(args.year, args.race, args.out)

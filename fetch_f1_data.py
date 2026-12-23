import argparse
import bisect
from collections import deque
from datetime import datetime, timedelta, timezone
import json
import os
import tempfile
import time

import fastf1
from fastf1.exceptions import DataNotLoadedError
import numpy as np
import pandas as pd
import requests
import requests_cache

OPENF1_BASE_URL = "https://api.openf1.org/v1"
OPENF1_MAX_REQ_PER_MIN = 28
OPENF1_MIN_INTERVAL_SEC = 0.4
OPENF1_CHUNK_MINUTES = 10


def _parse_iso_dt(value) -> datetime | None:
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return None
    text = str(value).strip()
    if not text or text.lower() in ("nat", "nan", "none"):
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _format_openf1_dt(dt: datetime) -> str:
    utc = dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)
    return utc.strftime("%Y-%m-%dT%H:%M:%S.%f" if utc.microsecond else "%Y-%m-%dT%H:%M:%S")


def _fmt_drv_num(value) -> str:
    text = str(value).strip()
    return str(int(text)) if text.isdigit() else text


def _clean_hex_color(value) -> str:
    if not isinstance(value, str):
        return "FFFFFF"
    cleaned = value.strip().lstrip("#").upper()
    return cleaned if len(cleaned) == 6 and all(c in "0123456789ABCDEF" for c in cleaned) else "FFFFFF"


def _last_name(full_name: str, last_name: str | None = None, fallback: str = "") -> str:
    if isinstance(last_name, str) and last_name.strip():
        return last_name.strip()
    parts = full_name.strip().split() if isinstance(full_name, str) else []
    return parts[-1] if parts else (fallback or "Driver")


def _norm_d(dist: float, track_len: float) -> float:
    d_val = round((dist / track_len) % 1.0, 4)
    return 0.0 if d_val >= 1.0 else d_val


def _finalize_cars(cars: list[dict]) -> list[dict]:
    ordered = sorted(
        cars,
        key=lambda c: (c["pos_hint"] if c["pos_hint"] is not None else 999, -c["race_dist"]),
    )
    return [
        {"n": c["n"], "d": c["d"], "lap": c["lap"], "drs": c["drs"], "pos": rank + 1}
        for rank, c in enumerate(ordered)
    ]


def _make_race_info(year: int, race_name: str, name: str, round_num: int, track: str, country: str) -> dict:
    return {
        "name": name or f"{race_name} Grand Prix",
        "round": max(1, int(round_num)),
        "year": int(year),
        "track": track or race_name,
        "country": country or race_name,
        "file": f"{year}/{race_name.lower().replace(' ', '_')}.json",
    }


def _has_valid_fastf1_data(session) -> bool:
    if session is None or getattr(session, "_laps", None) is None:
        return False
    if not getattr(session, "_pos_data", None) or not getattr(session, "_car_data", None):
        return False
    try:
        laps, results = session.laps, session.results
    except Exception:
        return False
    if laps is None or laps.empty or results is None or results.empty:
        return False
    if "LapStartTime" not in laps.columns or "Time" not in laps.columns:
        return False
    return bool(laps["LapStartTime"].notna().any() and laps["Time"].notna().any())


def _extract_event_meta(session) -> dict:
    if session is None:
        return {}
    try:
        event = session.event
        if event is None:
            return {}
        get = event.get if hasattr(event, "get") else event.__getitem__
        meta = {}
        for src, dst in (("EventName", "name"), ("Location", "track"), ("Country", "country")):
            val = get(src)
            if pd.notna(val) and str(val).strip():
                meta[dst] = str(val).strip()
        round_num = get("RoundNumber")
        if pd.notna(round_num) and int(round_num) >= 1:
            meta["round"] = int(round_num)
        return meta
    except Exception:
        return {}


def _extract_grid_positions(session) -> dict[str, int]:
    if session is None:
        return {}
    grid: dict[str, int] = {}
    try:
        results = session.results
        if results is None or results.empty:
            return grid
        for _, row in results.iterrows():
            drv_num, pos = row.get("DriverNumber"), row.get("GridPosition")
            if pd.notna(drv_num) and pd.notna(pos) and int(pos) >= 1:
                grid[_fmt_drv_num(drv_num)] = int(pos)
    except Exception:
        pass
    return grid


def _closed_loop_metrics(track_pts: list[list[float]]):
    pts = np.asarray(track_pts, dtype=np.float64)
    ab = np.roll(pts, -1, axis=0) - pts
    seg_len_sq = np.sum(ab * ab, axis=1)
    seg_len = np.sqrt(seg_len_sq)
    cum_len = np.concatenate(([0.0], np.cumsum(seg_len[:-1])))
    return pts, ab, seg_len_sq, seg_len, cum_len, float(np.sum(seg_len))


def _project_onto_track(points: np.ndarray, pts, ab, seg_len_sq, seg_len, cum_len) -> np.ndarray:
    safe_len_sq = np.where(seg_len_sq > 0.0, seg_len_sq, 1.0)
    arc_dists = np.empty(points.shape[0], dtype=np.float64)
    for start in range(0, points.shape[0], 512):
        batch = points[start : start + 512]
        ap = batch[:, None, :] - pts[None, :, :]
        t = np.clip(np.sum(ap * ab[None, :, :], axis=2) / safe_len_sq[None, :], 0.0, 1.0)
        t = np.where(seg_len_sq[None, :] > 0.0, t, 0.0)
        diff = batch[:, None, :] - (pts[None, :, :] + t[:, :, None] * ab[None, :, :])
        best_seg = np.argmin(np.sum(diff * diff, axis=2), axis=1)
        best_t = t[np.arange(batch.shape[0]), best_seg]
        arc_dists[start : start + batch.shape[0]] = cum_len[best_seg] + best_t * seg_len[best_seg]
    return arc_dists


class _OpenF1Client:
    def __init__(self, cache_path: str = os.path.join("cache", "openf1_http_cache")):
        cache_dir = os.path.dirname(cache_path)
        if cache_dir:
            os.makedirs(cache_dir, exist_ok=True)
        self.base_url = (os.environ.get("OPENF1_BASE_URL") or OPENF1_BASE_URL).rstrip("/")
        self.session = requests_cache.CachedSession(
            cache_path, expire_after=timedelta(hours=12), stale_if_error=True
        )
        self._window: deque[float] = deque()
        self._last_req: float | None = None

    def close(self) -> None:
        self.session.close()

    def _is_fresh_cache_hit(self, prep: requests.PreparedRequest) -> bool:
        try:
            cached = self.session.cache.get_response(self.session.cache.create_key(prep))
            return cached is not None and not cached.is_expired
        except Exception:
            return False

    def _wait_rate_limit(self) -> None:
        now = time.monotonic()
        while self._window and (now - self._window[0]) >= 60.0:
            self._window.popleft()
        wait = (self._window[0] + 60.0 - now) if len(self._window) >= OPENF1_MAX_REQ_PER_MIN else 0.0
        if self._last_req is not None:
            wait = max(wait, self._last_req + OPENF1_MIN_INTERVAL_SEC - now)
        if wait > 0.0:
            time.sleep(wait)
            now = time.monotonic()
            while self._window and (now - self._window[0]) >= 60.0:
                self._window.popleft()

    def _record_request(self) -> None:
        self._last_req = time.monotonic()
        self._window.append(self._last_req)

    @staticmethod
    def _retry_delay(resp: requests.Response, attempt: int) -> float:
        default = min(2.0 * (2**attempt), 60.0)
        header = resp.headers.get("Retry-After")
        if not header:
            return default
        try:
            return min(max(float(header.strip()), 0.5), 60.0)
        except ValueError:
            return default

    def get_json(self, path_and_query: str, allow_404: bool = False):
        url = f"{self.base_url}/{path_and_query.lstrip('/')}"
        prep = self.session.prepare_request(requests.Request("GET", url))
        prep.url = url  # preserve unencoded >= / <= query operators for OpenF1 and cache keys
        last_error: Exception | None = None

        for attempt in range(5):
            if not self._is_fresh_cache_hit(prep):
                self._wait_rate_limit()
            try:
                resp = self.session.send(prep, timeout=30)
                if not getattr(resp, "from_cache", False):
                    self._record_request()
            except (requests.exceptions.Timeout, requests.exceptions.ConnectionError) as exc:
                self._record_request()
                last_error = exc
                if attempt < 4:
                    time.sleep(min(0.5 * (2**attempt), 8.0))
                continue
            except requests.exceptions.RequestException as exc:
                raise RuntimeError(f"OpenF1 request failed for {url}: {exc}") from exc

            if resp.status_code == 404 and allow_404:
                return []
            if resp.status_code == 429:
                if attempt == 4:
                    raise RuntimeError(f"OpenF1 rate limit exceeded (HTTP 429) for {url}")
                time.sleep(self._retry_delay(resp, attempt))
                continue
            if resp.status_code >= 500:
                last_error = RuntimeError(f"OpenF1 server error HTTP {resp.status_code} for {url}")
                if attempt < 4:
                    time.sleep(min(1.0 * (2**attempt), 16.0))
                continue
            if resp.status_code != 200:
                raise RuntimeError(f"OpenF1 returned HTTP {resp.status_code} for {url}")
            try:
                return resp.json()
            except ValueError as exc:
                raise RuntimeError(f"OpenF1 returned invalid JSON for {url}: {exc}") from exc

        raise RuntimeError(f"OpenF1 request failed after 5 attempts for {url}: {last_error}")


def _build_from_fastf1(session, year: int, race_name: str) -> dict:
    meta = _extract_event_meta(session)
    race_info = _make_race_info(
        year, race_name,
        meta.get("name", ""), meta.get("round", 1),
        meta.get("track", ""), meta.get("country", ""),
    )

    drivers_map: dict[str, dict] = {}
    for _, row in session.results.iterrows():
        raw_num = row.get("DriverNumber")
        if pd.isna(raw_num):
            continue
        drv_num = _fmt_drv_num(raw_num)
        full_name = str(row.get("FullName") or "").strip()
        code = str(row.get("Abbreviation") or "").strip().upper() or _last_name(full_name, fallback=drv_num)[:3].upper()
        drivers_map[drv_num] = {
            "code": code,
            "name": _last_name(full_name, fallback=code),
            "team": str(row.get("TeamName") or "").strip() or "Unknown Team",
            "color": _clean_hex_color(row.get("TeamColor")),
        }
    if not drivers_map:
        raise ValueError("No driver metadata found in FastF1 session results.")

    track_pts = track_len = None
    for _, lap in session.laps.sort_values(by="LapTime", na_position="last").iterrows():
        try:
            pos_data = lap.get_pos_data()
            if pos_data is None or pos_data.empty:
                continue
            pts = pos_data[["X", "Y"]].dropna()
            if len(pts) <= 100:
                continue
            tel_lap = lap.get_telemetry()
            if tel_lap is None or tel_lap.empty or "Distance" not in tel_lap.columns:
                continue
            candidate_len = float(tel_lap["Distance"].max())
            candidate_pts = pts.astype(float).values.tolist()
            if candidate_len > 0 and sum(1 for x, y in candidate_pts if x or y) > 100:
                track_pts, track_len = candidate_pts, candidate_len
                print(f"Successfully got track layout from driver {lap.get('Driver', '?')} Lap {lap.get('LapNumber', '?')}")
                break
        except DataNotLoadedError:
            raise
        except Exception:
            continue

    if track_pts is None or track_len is None:
        raise ValueError("Could not find any lap with valid telemetry/position data to build track layout.")

    start_time = session.laps["LapStartTime"].dropna().min()
    end_time = session.laps["Time"].dropna().max()
    total_seconds = int((end_time - start_time).total_seconds())
    if total_seconds <= 0:
        raise ValueError("FastF1 session has non-positive race duration.")

    grid = _extract_grid_positions(session)
    driver_tel = {}
    print(f"Pre-processing {len(drivers_map)} drivers...")
    for drv_num in drivers_map:
        try:
            drv_laps = session.laps.pick_drivers(drv_num) if hasattr(session.laps, "pick_drivers") else session.laps.pick_driver(drv_num)
            if drv_laps is None or drv_laps.empty:
                continue
            tel = drv_laps.get_telemetry()
            if tel is None or tel.empty or "Distance" not in tel.columns:
                continue
            time_col = "SessionTime" if "SessionTime" in tel.columns else "Time"
            tel = tel[tel[time_col].notna()].copy().set_index(time_col).sort_index()
            if tel.empty:
                continue
            lap_pos = drv_laps[["Time", "Position"]].dropna().sort_values("Time")
            driver_tel[drv_num] = (
                tel, drv_laps,
                pd.Index(lap_pos["Time"]), [int(p) for p in lap_pos["Position"].tolist()],
                grid.get(drv_num),
            )
        except DataNotLoadedError:
            raise
        except Exception as exc:
            print(f"Driver {drv_num} skipping: {exc}")

    if not driver_tel:
        raise ValueError("No valid driver telemetry available in FastF1 session.")

    print(f"Sampling {total_seconds}s at 1.0s intervals...")
    frames = []
    for s in range(total_seconds):
        target = start_time + pd.Timedelta(seconds=s)
        frame_cars = []
        for drv_num, (tel, drv_laps, pos_idx_src, pos_vals, grid_pos) in driver_tel.items():
            try:
                idx = tel.index.get_indexer([target], method="nearest")[0]
                if idx < 0:
                    continue
                row = tel.iloc[idx]
                if abs((row.name - target).total_seconds()) > 2.0 or pd.isna(row["Distance"]):
                    continue
                dist = float(row["Distance"])
                cur_lap = drv_laps[(drv_laps["LapStartTime"] <= target) & (drv_laps["Time"] >= target)]
                if not cur_lap.empty and pd.notna(cur_lap.iloc[0]["LapNumber"]):
                    lap_num = max(1, int(cur_lap.iloc[0]["LapNumber"]))
                elif "LapNumber" in row.index and pd.notna(row["LapNumber"]):
                    lap_num = max(1, int(row["LapNumber"]))
                else:
                    lap_num = 1
                drs_raw = row["DRS"] if "DRS" in row.index else 0
                pos_hint = None
                if len(pos_idx_src) > 0:
                    p_idx = pos_idx_src.get_indexer([target], method="ffill")[0]
                    if p_idx != -1 and pos_vals[p_idx] >= 1:
                        pos_hint = pos_vals[p_idx]
                frame_cars.append({
                    "n": drv_num,
                    "d": _norm_d(dist, track_len),
                    "lap": lap_num,
                    "drs": 1 if pd.notna(drs_raw) and float(drs_raw) > 0 else 0,
                    "pos_hint": pos_hint if pos_hint is not None else grid_pos,
                    "race_dist": (lap_num - 1) * track_len + dist,
                })
            except Exception:
                continue
        if frame_cars:
            frames.append({"t": s, "flag": "green", "sc": False, "cars": _finalize_cars(frame_cars)})

    if not frames:
        raise ValueError("No valid telemetry frames generated from FastF1 data.")
    return {"race": race_info, "drivers": drivers_map, "track": track_pts, "frames": frames}


def _resolve_openf1_session(client: _OpenF1Client, year: int, race_name: str, meta: dict):
    meetings = client.get_json(f"meetings?year={int(year)}")
    if not isinstance(meetings, list) or not meetings:
        raise ValueError(f"No OpenF1 meetings found for year {year}.")

    race_meetings = [
        m for m in meetings
        if "testing" not in str(m.get("meeting_name") or "").lower()
        and "testing" not in str(m.get("meeting_official_name") or "").lower()
    ] or meetings
    race_meetings.sort(key=lambda m: _parse_iso_dt(m.get("date_start")) or datetime.max.replace(tzinfo=timezone.utc))

    queries = []
    for raw in (race_name, meta.get("name"), meta.get("track"), meta.get("country")):
        if isinstance(raw, str) and raw.strip():
            for q in (raw.strip().lower(), raw.lower().replace("grand prix", "").strip()):
                if q and q not in queries:
                    queries.append(q)

    best_score, matched, matched_round = -1, None, 1
    for idx, m in enumerate(race_meetings, start=1):
        fields = [
            str(m.get(k) or "").strip().lower()
            for k in ("location", "country_name", "circuit_short_name", "meeting_name", "meeting_official_name")
        ]
        score = -1
        for q_idx, q in enumerate(queries):
            weight = 100 - q_idx * 10
            if any(q == f for f in fields if f):
                score = max(score, weight + 50)
            elif any(q in f for f in fields if f):
                score = max(score, weight)
        if score > best_score:
            best_score, matched, matched_round = score, m, idx

    if matched is None or best_score < 0:
        raise ValueError(f"Could not find an OpenF1 meeting matching '{race_name}' in {year}.")
    meeting_key = matched.get("meeting_key")
    if meeting_key is None:
        raise ValueError(f"OpenF1 meeting for '{race_name}' ({year}) is missing meeting_key.")

    sessions = client.get_json(f"sessions?meeting_key={int(meeting_key)}")
    if not isinstance(sessions, list) or not sessions:
        raise ValueError(f"No OpenF1 sessions found for {year} {race_name} (meeting_key={meeting_key}).")

    race_session = None
    for s in sessions:
        name = str(s.get("session_name") or "").strip().lower()
        s_type = str(s.get("session_type") or "").strip().lower()
        if name == "race":
            race_session = s
            break
        if race_session is None and s_type == "race" and "sprint" not in name:
            race_session = s
    if race_session is None:
        raise ValueError(f"No Race session found in OpenF1 for {year} {race_name}.")
    return matched, matched_round, race_session


def _build_race_control_timeline(rc_events: list[dict], start_time: datetime) -> list[tuple[float, str, bool]]:
    parsed = sorted(
        ((dt, ev) for ev in rc_events if (dt := _parse_iso_dt(ev.get("date"))) is not None),
        key=lambda item: item[0],
    )
    track_yellow = sc_active = False
    yellow_sectors: set[int] = set()
    timeline: list[tuple[float, str, bool]] = []

    for dt, ev in parsed:
        flag = str(ev.get("flag") or "").strip().upper()
        scope = str(ev.get("scope") or "").strip().upper()
        msg = str(ev.get("message") or "").strip().upper()
        sector_raw = ev.get("sector")
        sector = int(sector_raw) if sector_raw is not None and str(sector_raw).isdigit() else None

        if "SAFETY CAR DEPLOYED" in msg:
            sc_active = True
        elif "SAFETY CAR IN THIS LAP" in msg or "VIRTUAL SAFETY CAR ENDING" in msg:
            sc_active = False

        if flag in ("YELLOW", "DOUBLE YELLOW"):
            if scope == "SECTOR" and sector is not None:
                yellow_sectors.add(sector)
            elif scope != "DRIVER":
                track_yellow = True
        elif flag in ("GREEN", "CLEAR"):
            if scope == "SECTOR" and sector is not None:
                yellow_sectors.discard(sector)
            elif scope != "DRIVER":
                track_yellow = False
                yellow_sectors.clear()

        timeline.append(((dt - start_time).total_seconds(), "Y" if (track_yellow or yellow_sectors) else "green", sc_active))
    return timeline


def _iter_valid_locations(rows):
    if not isinstance(rows, list):
        return
    for row in rows:
        x, y, dt = row.get("x"), row.get("y"), _parse_iso_dt(row.get("date"))
        if x is None or y is None or dt is None:
            continue
        xf, yf = float(x), float(y)
        if np.isfinite(xf) and np.isfinite(yf):
            yield row.get("driver_number"), dt, xf, yf


def _build_from_openf1(year: int, race_name: str, session=None) -> dict:
    meta = _extract_event_meta(session)
    grid = _extract_grid_positions(session)
    client = _OpenF1Client()
    try:
        meeting, meeting_round, race_session = _resolve_openf1_session(client, year, race_name, meta)
        session_key = int(race_session["session_key"])
        race_info = _make_race_info(
            year, race_name,
            meta.get("name") or str(meeting.get("meeting_name") or "").strip(),
            meta.get("round") or meeting_round,
            meta.get("track") or str(meeting.get("location") or meeting.get("circuit_short_name") or "").strip(),
            meta.get("country") or str(meeting.get("country_name") or "").strip(),
        )

        drivers_raw = client.get_json(f"drivers?session_key={session_key}")
        if not isinstance(drivers_raw, list) or not drivers_raw:
            raise ValueError(f"No OpenF1 driver metadata found for {year} {race_name}.")
        drivers_map: dict[str, dict] = {}
        for drv in drivers_raw:
            if drv.get("driver_number") is None:
                continue
            drv_num = _fmt_drv_num(drv["driver_number"])
            full_name = str(drv.get("full_name") or drv.get("broadcast_name") or "").strip()
            last = _last_name(full_name, drv.get("last_name"), str(drv.get("name_acronym") or drv_num))
            code = str(drv.get("name_acronym") or "").strip().upper() or last[:3].upper()
            drivers_map[drv_num] = {
                "code": code,
                "name": last,
                "team": str(drv.get("team_name") or "").strip() or "Unknown Team",
                "color": _clean_hex_color(drv.get("team_colour")),
            }
        if not drivers_map:
            raise ValueError(f"OpenF1 driver list was empty for {year} {race_name}.")

        laps_raw = client.get_json(f"laps?session_key={session_key}")
        if not isinstance(laps_raw, list) or not laps_raw:
            raise RuntimeError(f"No lap data available in OpenF1 for {year} {race_name} (session_key={session_key}).")

        lap_events: dict[str, list[tuple[datetime, int]]] = {k: [] for k in drivers_map}
        lap1_starts, all_starts, all_ends, track_candidates = [], [], [], []
        for lap in laps_raw:
            if lap.get("driver_number") is None:
                continue
            drv_num = _fmt_drv_num(lap["driver_number"])
            lap_num = max(1, int(lap["lap_number"])) if lap.get("lap_number") is not None else 1
            lap_start = _parse_iso_dt(lap.get("date_start"))
            if lap_start is None:
                continue
            all_starts.append(lap_start)
            if lap_num == 1:
                lap1_starts.append(lap_start)
            if drv_num in lap_events:
                lap_events[drv_num].append((lap_start, lap_num))
            try:
                dur = float(lap["lap_duration"]) if lap.get("lap_duration") is not None else 0.0
            except (TypeError, ValueError):
                dur = 0.0
            if np.isfinite(dur) and dur > 0.0:
                lap_end = lap_start + timedelta(seconds=dur)
                all_ends.append(lap_end)
                if not lap.get("is_pit_out_lap"):
                    track_candidates.append((0 if lap_num > 1 else 1, dur, drv_num, lap_start, lap_end, lap_num))

        start_time = min(lap1_starts) if lap1_starts else (min(all_starts) if all_starts else _parse_iso_dt(race_session.get("date_start")))
        end_time = max(all_ends) if all_ends else _parse_iso_dt(race_session.get("date_end"))
        if start_time is None or end_time is None:
            raise ValueError(f"Could not determine race start/end window for {year} {race_name}.")
        total_seconds = int((end_time - start_time).total_seconds())
        if total_seconds <= 0:
            raise ValueError(f"Race {year} {race_name} has invalid duration ({total_seconds}s).")

        driver_laps = {}
        for drv_num, evs in lap_events.items():
            ordered = sorted(evs, key=lambda item: item[0])
            driver_laps[drv_num] = ([(dt - start_time).total_seconds() for dt, _ in ordered], [n for _, n in ordered])

        track_pts = track_metrics = None
        for _, _, drv_num, lap_start, lap_end, lap_num in sorted(track_candidates, key=lambda x: (x[0], x[1]))[:15]:
            query = (
                f"location?session_key={session_key}&driver_number={drv_num}"
                f"&date>={_format_openf1_dt(lap_start)}&date<={_format_openf1_dt(lap_end)}"
            )
            parsed = sorted(((dt, x, y) for _, dt, x, y in _iter_valid_locations(client.get_json(query, allow_404=True))), key=lambda x: x[0])
            pts = [[x, y] for _, x, y in parsed]
            if len(pts) <= 100 or sum(1 for x, y in pts if x or y) <= 100:
                continue
            metrics = _closed_loop_metrics(pts)
            if metrics[5] > 0.0:
                track_pts, track_metrics = pts, metrics
                print(f"Successfully got track layout from OpenF1 driver {drv_num} Lap {lap_num}")
                break
        if track_pts is None or track_metrics is None:
            raise ValueError("Could not find any lap with valid OpenF1 location data to build track layout.")
        pts_arr, ab_arr, seg_len_sq, seg_len, cum_len, track_len = track_metrics

        pos_raw = client.get_json(f"position?session_key={session_key}", allow_404=True)
        pos_entries: dict[str, list[tuple[float, int]]] = {k: [] for k in drivers_map}
        for entry in pos_raw if isinstance(pos_raw, list) else []:
            dt = _parse_iso_dt(entry.get("date"))
            if dt is None or entry.get("driver_number") is None or entry.get("position") is None:
                continue
            drv_num, pos_int = _fmt_drv_num(entry["driver_number"]), int(entry["position"])
            if drv_num in pos_entries and pos_int >= 1:
                pos_entries[drv_num].append(((dt - start_time).total_seconds(), pos_int))
        driver_pos = {}
        for drv_num, entries in pos_entries.items():
            entries.sort(key=lambda x: x[0])
            driver_pos[drv_num] = ([e[0] for e in entries], [e[1] for e in entries])
            if drv_num not in grid and entries:
                grid[drv_num] = entries[0][1]

        rc_raw = client.get_json(f"race_control?session_key={session_key}", allow_404=True)
        rc_timeline = _build_race_control_timeline(rc_raw if isinstance(rc_raw, list) else [], start_time)

        driver_loc: dict[str, list[tuple[float, float, float]]] = {k: [] for k in drivers_map}
        cursor = start_time - timedelta(seconds=5)
        loc_end = end_time + timedelta(seconds=5)
        chunk = timedelta(minutes=OPENF1_CHUNK_MINUTES)
        while cursor < loc_end:
            nxt = min(cursor + chunk, loc_end)
            query = f"location?session_key={session_key}&date>={_format_openf1_dt(cursor)}&date<{_format_openf1_dt(nxt)}"
            for drv_raw, dt, x, y in _iter_valid_locations(client.get_json(query, allow_404=True)):
                if drv_raw is not None and (drv_num := _fmt_drv_num(drv_raw)) in driver_loc:
                    driver_loc[drv_num].append(((dt - start_time).total_seconds(), x, y))
            cursor = nxt

        print(f"Pre-processing {len(drivers_map)} drivers from OpenF1...")
        ticks = np.arange(total_seconds, dtype=np.float64)
        driver_series = {}
        for drv_num, samples in driver_loc.items():
            if not samples:
                continue
            samples.sort(key=lambda x: x[0])
            arr = np.asarray(samples, dtype=np.float64)
            t_arr, xy_arr = arr[:, 0], arr[:, 1:3]
            right = np.searchsorted(t_arr, ticks, side="left")
            left = np.clip(right - 1, 0, len(t_arr) - 1)
            right = np.clip(right, 0, len(t_arr) - 1)
            l_diff, r_diff = np.abs(t_arr[left] - ticks), np.abs(t_arr[right] - ticks)
            use_left = l_diff <= r_diff
            best_idx = np.where(use_left, left, right)
            valid = np.where(use_left, l_diff, r_diff) <= 2.0
            if not np.any(valid):
                continue
            full_arc = np.full(total_seconds, np.nan, dtype=np.float64)
            full_arc[valid] = _project_onto_track(xy_arr[best_idx[valid]], pts_arr, ab_arr, seg_len_sq, seg_len, cum_len)
            driver_series[drv_num] = (
                valid, full_arc, *driver_laps[drv_num], *driver_pos[drv_num], grid.get(drv_num)
            )
        if not driver_series:
            raise ValueError(f"No OpenF1 location telemetry found for {year} {race_name}.")

        print(f"Sampling {total_seconds}s at 1.0s intervals...")
        frames, rc_idx, flag, sc = [], 0, "green", False
        for s in range(total_seconds):
            while rc_idx < len(rc_timeline) and rc_timeline[rc_idx][0] <= s:
                _, flag, sc = rc_timeline[rc_idx]
                rc_idx += 1
            frame_cars = []
            for drv_num, (valid, arc, lap_ts, lap_ns, pos_ts, pos_vs, grid_pos) in driver_series.items():
                if not valid[s]:
                    continue
                arc_dist = float(arc[s])
                l_idx = bisect.bisect_right(lap_ts, s) - 1 if lap_ts else -1
                lap_num = lap_ns[l_idx] if l_idx >= 0 else 1
                p_idx = bisect.bisect_right(pos_ts, s) - 1 if pos_ts else -1
                pos_hint = pos_vs[p_idx] if p_idx >= 0 else grid_pos
                frame_cars.append({
                    "n": drv_num,
                    "d": _norm_d(arc_dist, track_len),
                    "lap": lap_num,
                    "drs": 0,
                    "pos_hint": pos_hint,
                    "race_dist": (lap_num - 1) * track_len + arc_dist,
                })
            if frame_cars:
                frames.append({"t": s, "flag": flag, "sc": sc, "cars": _finalize_cars(frame_cars)})

        if not frames:
            raise ValueError(f"No valid telemetry frames generated from OpenF1 for {year} {race_name}.")
        return {"race": race_info, "drivers": drivers_map, "track": track_pts, "frames": frames}
    finally:
        client.close()


def _write_json_output(output_file: str, data: dict) -> None:
    out_dir = os.path.dirname(output_file)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=".f1_tmp_", suffix=".json", dir=out_dir or ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        os.replace(tmp_path, output_file)
    except Exception:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise


def fetch_race(year, race_name, output_file):
    print(f"Loading {year} {race_name}...")
    os.makedirs("cache", exist_ok=True)
    fastf1.Cache.enable_cache("cache")

    session = None
    try:
        session = fastf1.get_session(year, race_name, "R")
        session.load(telemetry=True, laps=True, weather=False)
    except (DataNotLoadedError, Exception) as exc:
        print(f"FastF1 primary load incomplete ({exc}); checking fallback...")

    output = None
    if _has_valid_fastf1_data(session):
        try:
            output = _build_from_fastf1(session, year, race_name)
        except (DataNotLoadedError, ValueError) as exc:
            print(f"FastF1 extraction unavailable ({exc}); falling back to OpenF1...")

    if output is None:
        print("FastF1 telemetry/laps unavailable; falling back to OpenF1 API...")
        output = _build_from_openf1(year, race_name, session=session)

    _write_json_output(output_file, output)
    print(f"Success! {output_file} ({len(output['frames'])} frames)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--year", type=int, default=2026)
    parser.add_argument("--race", type=str, default="Singapore")
    parser.add_argument("--out", type=str, default="F1/Resources/singapore_2026.json")
    args = parser.parse_args()
    fetch_race(args.year, args.race, args.out)

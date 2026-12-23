import ast
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlparse

import pandas as pd
from fastf1.exceptions import DataNotLoadedError

import fetch_f1_data
from tests import validate_telemetry_schema

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FETCH_SCRIPT = os.path.join(REPO_ROOT, "fetch_f1_data.py")


class _UnloadedFastF1Session:
    """Mock FastF1 Session whose .laps raises DataNotLoadedError while event/results exist."""

    def __init__(self, event=None, results=None):
        self.event = event
        self._results = results
        self._laps = None
        self._pos_data = None
        self._car_data = None

    def load(self, telemetry=True, laps=True, weather=False):
        # Simulates FastF1 @soft_exceptions behavior when live timing returns 401:
        # _laps / _pos_data / _car_data remain unset.
        return None

    @property
    def laps(self):
        raise DataNotLoadedError("The data you are trying to access has not been loaded yet.")

    @property
    def results(self):
        if self._results is None:
            raise DataNotLoadedError("Results not loaded")
        return self._results


def _build_mock_openf1_data(
    include_race_control: bool = True,
    empty_laps: bool = False,
):
    race_start = datetime(2026, 10, 11, 12, 0, 0, tzinfo=timezone.utc)
    race_end = race_start + timedelta(seconds=36)

    meetings = [
        {
            "meeting_key": 9001,
            "meeting_name": "Pre-Season Testing",
            "meeting_official_name": "FORMULA 1 PRE-SEASON TESTING 2026",
            "location": "Sakhir",
            "country_name": "Bahrain",
            "circuit_short_name": "Sakhir",
            "date_start": "2026-02-26T07:00:00+00:00",
        },
        {
            "meeting_key": 1201,
            "meeting_name": "Australian Grand Prix",
            "meeting_official_name": "FORMULA 1 AUSTRALIAN GRAND PRIX 2026",
            "location": "Melbourne",
            "country_name": "Australia",
            "circuit_short_name": "Melbourne",
            "date_start": "2026-03-08T04:00:00+00:00",
        },
        {
            "meeting_key": 1296,
            "meeting_name": "Singapore Grand Prix",
            "meeting_official_name": "FORMULA 1 SINGAPORE AIRLINES SINGAPORE GRAND PRIX 2026",
            "location": "Marina Bay",
            "country_name": "Singapore",
            "circuit_short_name": "Singapore",
            "date_start": "2026-10-11T12:00:00+00:00",
        },
    ]

    sessions = [
        {
            "session_key": 11387,
            "meeting_key": 1296,
            "session_name": "Qualifying",
            "session_type": "Qualifying",
            "date_start": "2026-10-10T13:00:00+00:00",
            "date_end": "2026-10-10T14:00:00+00:00",
        },
        {
            "session_key": 11388,
            "meeting_key": 1296,
            "session_name": "Race",
            "session_type": "Race",
            "date_start": "2026-10-11T12:00:00+00:00",
            "date_end": race_end.isoformat(),
        },
    ]

    drivers = [
        {
            "driver_number": 4,
            "name_acronym": "NOR",
            "full_name": "Lando NORRIS",
            "last_name": "Norris",
            "team_name": "McLaren",
            "team_colour": "FF8000",
        },
        {
            "driver_number": 1,
            "name_acronym": "VER",
            "full_name": "Max VERSTAPPEN",
            "last_name": "Verstappen",
            "team_name": "Red Bull Racing",
            "team_colour": "3671C6",
        },
        {
            "driver_number": 44,
            "name_acronym": "HAM",
            "full_name": "Lewis HAMILTON",
            "last_name": "Hamilton",
            "team_name": "Ferrari",
            "team_colour": "#E80020",
        },
    ]

    if empty_laps:
        laps = []
    else:
        lap2_start = race_start + timedelta(seconds=12)
        lap3_start = race_start + timedelta(seconds=24)
        laps = [
            # Null date_start and null lap_duration on Lap 1 (common OpenF1 edge case)
            {"driver_number": 4, "lap_number": 1, "date_start": None, "lap_duration": None, "is_pit_out_lap": False},
            {"driver_number": 1, "lap_number": 1, "date_start": race_start.isoformat(), "lap_duration": 12.0, "is_pit_out_lap": False},
            {"driver_number": 44, "lap_number": 1, "date_start": race_start.isoformat(), "lap_duration": 12.5, "is_pit_out_lap": False},
            # Lap 2 (used for track layout too: 12s duration)
            {"driver_number": 4, "lap_number": 2, "date_start": lap2_start.isoformat(), "lap_duration": 12.0, "is_pit_out_lap": False},
            {"driver_number": 1, "lap_number": 2, "date_start": lap2_start.isoformat(), "lap_duration": 12.2, "is_pit_out_lap": False},
            {"driver_number": 44, "lap_number": 2, "date_start": (lap2_start + timedelta(seconds=0.5)).isoformat(), "lap_duration": 12.5, "is_pit_out_lap": False},
            # Lap 3
            {"driver_number": 4, "lap_number": 3, "date_start": lap3_start.isoformat(), "lap_duration": 12.0, "is_pit_out_lap": False},
            {"driver_number": 1, "lap_number": 3, "date_start": (lap3_start + timedelta(seconds=0.2)).isoformat(), "lap_duration": 11.8, "is_pit_out_lap": False},
        ]

    # Generate 150 location points per 12s lap (12.5 Hz) over 36 seconds = 450 points per driver
    # Driver 44 has partial telemetry (only first 20 seconds)
    locations = []
    if not empty_laps:
        total_steps = 36 * 12  # 432 samples (every ~0.0833s -> 144 samples per 12s lap > 100)
        for drv_num, phase_offset, max_sec in ((4, 0.0, 36.0), (1, -0.04, 36.0), (44, -0.08, 20.0)):
            for step in range(total_steps + 1):
                t_sec = step / 12.0
                if t_sec > max_sec:
                    break
                dt = race_start + timedelta(seconds=t_sec)
                theta = 2.0 * math.pi * ((t_sec / 12.0) + phase_offset)
                x = round(1000.0 * math.cos(theta) + 100.0, 3)
                y = round(700.0 * math.sin(theta) + 50.0, 3)
                locations.append(
                    {
                        "driver_number": drv_num,
                        "date": dt.isoformat(),
                        "x": x,
                        "y": y,
                        "z": 0.0,
                    }
                )

    positions = [
        {"driver_number": 4, "date": race_start.isoformat(), "position": 1},
        {"driver_number": 1, "date": race_start.isoformat(), "position": 2},
        # Driver 44 omitted from early position entries to test GridPosition/fallback
        {"driver_number": 1, "date": (race_start + timedelta(seconds=15)).isoformat(), "position": 1},
        {"driver_number": 4, "date": (race_start + timedelta(seconds=15)).isoformat(), "position": 2},
        {"driver_number": 44, "date": (race_start + timedelta(seconds=15)).isoformat(), "position": 3},
    ]

    race_control = []
    if include_race_control:
        race_control = [
            {
                "date": (race_start + timedelta(seconds=5)).isoformat(),
                "flag": "YELLOW",
                "scope": "Sector",
                "sector": 2,
                "message": "YELLOW IN TRACK SECTOR 2",
            },
            {
                "date": (race_start + timedelta(seconds=8)).isoformat(),
                "flag": "YELLOW",
                "scope": "Track",
                "message": "SAFETY CAR DEPLOYED",
            },
            {
                "date": (race_start + timedelta(seconds=14)).isoformat(),
                "flag": "CLEAR",
                "scope": "Sector",
                "sector": 2,
                "message": "CLEAR IN TRACK SECTOR 2",
            },
            {
                "date": (race_start + timedelta(seconds=16)).isoformat(),
                "flag": "GREEN",
                "scope": "Track",
                "message": "SAFETY CAR IN THIS LAP",
            },
        ]

    return {
        "meetings": meetings,
        "sessions": sessions,
        "drivers": drivers,
        "laps": laps,
        "locations": locations,
        "positions": positions,
        "race_control": race_control,
    }


def _start_mock_openf1_server(dataset: dict, race_control_status: int = 200):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            return

        def _send_json(self, payload, status=200):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path
            raw_query = unquote(parsed.query)
            qs = parse_qs(parsed.query)

            if path == "/v1/meetings":
                self._send_json(dataset["meetings"])
                return
            if path == "/v1/sessions":
                self._send_json(dataset["sessions"])
                return
            if path == "/v1/drivers":
                self._send_json(dataset["drivers"])
                return
            if path == "/v1/laps":
                self._send_json(dataset["laps"])
                return
            if path == "/v1/position":
                self._send_json(dataset["positions"])
                return
            if path == "/v1/race_control":
                if race_control_status == 404:
                    self._send_json([], status=404)
                else:
                    self._send_json(dataset["race_control"])
                return
            if path == "/v1/location":
                drv_filter = qs.get("driver_number", [None])[0]
                start_dt = None
                end_dt = None
                end_inclusive = False
                for part in raw_query.split("&"):
                    if part.startswith("date>="):
                        start_dt = fetch_f1_data._parse_iso_dt(part[len("date>="):])
                    elif part.startswith("date<="):
                        end_dt = fetch_f1_data._parse_iso_dt(part[len("date<="):])
                        end_inclusive = True
                    elif part.startswith("date<"):
                        end_dt = fetch_f1_data._parse_iso_dt(part[len("date<"):])
                        end_inclusive = False

                rows = []
                for row in dataset["locations"]:
                    if drv_filter is not None and str(row["driver_number"]) != str(drv_filter):
                        continue
                    row_dt = fetch_f1_data._parse_iso_dt(row["date"])
                    if start_dt is not None and row_dt < start_dt:
                        continue
                    if end_dt is not None:
                        if end_inclusive and row_dt > end_dt:
                            continue
                        if not end_inclusive and row_dt >= end_dt:
                            continue
                    rows.append(row)
                self._send_json(rows)
                return

            self._send_json({"detail": "Not found"}, status=404)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread


class TestFetchF1Data(unittest.TestCase):
    def test_cli_defaults_preserved(self):
        with open(FETCH_SCRIPT, "r", encoding="utf-8") as f:
            tree = ast.parse(f.read(), filename=FETCH_SCRIPT)

        add_arg_calls = []
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "add_argument"
                and node.args
                and isinstance(node.args[0], ast.Constant)
            ):
                flag = node.args[0].value
                kwargs = {}
                for kw in node.keywords:
                    if kw.arg == "default":
                        kwargs["default"] = ast.literal_eval(kw.value)
                    elif kw.arg == "type" and isinstance(kw.value, ast.Name):
                        kwargs["type"] = kw.value.id
                add_arg_calls.append((flag, kwargs))

        by_flag = {flag: kw for flag, kw in add_arg_calls}
        self.assertEqual(by_flag.get("--year", {}).get("default"), 2026)
        self.assertEqual(by_flag.get("--year", {}).get("type"), "int")
        self.assertEqual(by_flag.get("--race", {}).get("default"), "Singapore")
        self.assertEqual(by_flag.get("--race", {}).get("type"), "str")
        self.assertEqual(by_flag.get("--out", {}).get("default"), "F1/Resources/singapore_2026.json")
        self.assertEqual(by_flag.get("--out", {}).get("type"), "str")

    def test_offline_openf1_fallback_with_edge_cases(self):
        dataset = _build_mock_openf1_data(include_race_control=True, empty_laps=False)
        server, _ = _start_mock_openf1_server(dataset, race_control_status=200)
        port = server.server_address[1]

        mock_event = {
            "EventName": "Singapore Grand Prix",
            "RoundNumber": 17,
            "Location": "Marina Bay",
            "Country": "Singapore",
        }
        # GridPosition NaN for driver 44
        mock_results = pd.DataFrame(
            [
                {"DriverNumber": "4", "GridPosition": 1.0},
                {"DriverNumber": "1", "GridPosition": 2.0},
                {"DriverNumber": "44", "GridPosition": float("nan")},
            ]
        )
        unloaded_session = _UnloadedFastF1Session(event=mock_event, results=mock_results)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "out", "singapore_2026.json")
            orig_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                with (
                    patch.dict(os.environ, {"OPENF1_BASE_URL": f"http://127.0.0.1:{port}/v1"}),
                    patch.object(fetch_f1_data.fastf1.Cache, "enable_cache", return_value=None),
                    patch.object(fetch_f1_data.fastf1, "get_session", return_value=unloaded_session),
                ):
                    fetch_f1_data.fetch_race(2026, "Singapore", out_path)
            finally:
                os.chdir(orig_cwd)
                server.shutdown()
                server.server_close()

            self.assertTrue(os.path.isfile(out_path))
            with open(out_path, "r", encoding="utf-8") as f:
                output = json.load(f)

            validate_telemetry_schema(output)
            self.assertEqual(output["race"]["year"], 2026)
            self.assertEqual(output["race"]["round"], 17)
            flags = {frame["flag"] for frame in output["frames"]}
            sc_states = {frame["sc"] for frame in output["frames"]}
            self.assertIn("Y", flags)
            self.assertIn("green", flags)
            self.assertIn(True, sc_states)
            self.assertIn(False, sc_states)

    def test_offline_missing_race_control_and_partial_drivers(self):
        dataset = _build_mock_openf1_data(include_race_control=False, empty_laps=False)
        server, _ = _start_mock_openf1_server(dataset, race_control_status=404)
        port = server.server_address[1]
        unloaded_session = _UnloadedFastF1Session(event=None, results=None)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "singapore_partial.json")
            orig_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                with (
                    patch.dict(os.environ, {"OPENF1_BASE_URL": f"http://127.0.0.1:{port}/v1"}),
                    patch.object(fetch_f1_data.fastf1.Cache, "enable_cache", return_value=None),
                    patch.object(fetch_f1_data.fastf1, "get_session", return_value=unloaded_session),
                ):
                    fetch_f1_data.fetch_race(2026, "Singapore", out_path)
            finally:
                os.chdir(orig_cwd)
                server.shutdown()
                server.server_close()

            with open(out_path, "r", encoding="utf-8") as f:
                output = json.load(f)

            validate_telemetry_schema(output)
            self.assertTrue(all(frame["flag"] == "green" and frame["sc"] is False for frame in output["frames"]))
            # Round should be derived from non-testing meetings sorted by date_start (Australia=1, Singapore=2)
            self.assertEqual(output["race"]["round"], 2)

    def test_offline_unavailable_session_raises_descriptive_error(self):
        dataset = _build_mock_openf1_data(include_race_control=False, empty_laps=True)
        server, _ = _start_mock_openf1_server(dataset, race_control_status=200)
        port = server.server_address[1]
        unloaded_session = _UnloadedFastF1Session(event=None, results=None)

        with tempfile.TemporaryDirectory() as tmpdir:
            out_path = os.path.join(tmpdir, "empty.json")
            orig_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                with (
                    patch.dict(os.environ, {"OPENF1_BASE_URL": f"http://127.0.0.1:{port}/v1"}),
                    patch.object(fetch_f1_data.fastf1.Cache, "enable_cache", return_value=None),
                    patch.object(fetch_f1_data.fastf1, "get_session", return_value=unloaded_session),
                ):
                    with self.assertRaises((ValueError, RuntimeError)) as ctx:
                        fetch_f1_data.fetch_race(2026, "Singapore", out_path)
                    self.assertNotIsInstance(ctx.exception, DataNotLoadedError)
                    self.assertIn("No lap data available", str(ctx.exception))
            finally:
                os.chdir(orig_cwd)
                server.shutdown()
                server.server_close()

    def test_live_default_cli_fetch(self):
        require_live = os.environ.get("F1_REQUIRE_LIVE") == "1"
        default_out = os.path.join(REPO_ROOT, "F1", "Resources", "singapore_2026.json")

        with tempfile.TemporaryDirectory() as tmpdir:
            backup_default = None
            if os.path.exists(default_out):
                backup_default = os.path.join(tmpdir, "preexisting_singapore_2026.json")
                shutil.copy2(default_out, backup_default)

            try:
                proc = subprocess.run(
                    ["uv", "run", "fetch_f1_data.py"],
                    cwd=REPO_ROOT,
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                if proc.returncode != 0:
                    combined = f"{proc.stdout}\n{proc.stderr}"
                    network_markers = (
                        "NameResolutionError",
                        "Failed to resolve",
                        "Temporary failure in name resolution",
                        "nodename nor servname",
                        "Network is unreachable",
                        "ConnectionError",
                        "ConnectTimeout",
                        "Failed to establish a new connection",
                    )
                    if not require_live and any(m in combined for m in network_markers):
                        self.skipTest(f"Live network unavailable in sandbox (set F1_REQUIRE_LIVE=1 to enforce): {combined[-500:]}")
                    self.fail(f"uv run fetch_f1_data.py failed (rc={proc.returncode}):\n{combined}")

                self.assertTrue(os.path.isfile(default_out), f"Expected {default_out} to exist")
                with open(default_out, "r", encoding="utf-8") as f:
                    data = json.load(f)
                validate_telemetry_schema(data)
                self.assertEqual(data["race"]["year"], 2026)

                temp_out = os.path.join(tmpdir, "custom_singapore.json")
                proc_custom = subprocess.run(
                    ["uv", "run", "python3", "fetch_f1_data.py", "--out", temp_out],
                    cwd=REPO_ROOT,
                    capture_output=True,
                    text=True,
                    timeout=300,
                )
                self.assertEqual(
                    proc_custom.returncode,
                    0,
                    f"fetch_f1_data.py --out failed:\n{proc_custom.stdout}\n{proc_custom.stderr}",
                )
                with open(temp_out, "r", encoding="utf-8") as f:
                    custom_data = json.load(f)
                validate_telemetry_schema(custom_data)
            finally:
                if backup_default and os.path.exists(backup_default):
                    shutil.move(backup_default, default_out)
                elif os.path.exists(default_out):
                    os.remove(default_out)


if __name__ == "__main__":
    unittest.main()

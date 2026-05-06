# F1 Race Replay Screen Saver

A macOS screen saver that replays F1 races using telemetry data.

## Installation (Unsigned Package)

Since this package and screen saver are currently unsigned, macOS Gatekeeper will block them by default. Follow these steps to install:

### 1. Download and Prepare
Download the `Miami_F1.pkg` from the [Releases](https://github.com/QUBITABHAY/f1_race_replay/releases) page.

### 2. Remove Quarantine Flag
Open Terminal and run the following command on the downloaded package:
```bash
xattr -d com.apple.quarantine Miami_F1.pkg
```

### 3. Install
Install the package using the macOS installer utility:
```bash
sudo installer -pkg Miami_F1.pkg -target /
```

### 4. Security Permissions
1. Open **System Settings** > **Privacy & Security**.
2. Scroll down to the **Security** section.
3. If you see a message saying `"F1.saver" was blocked`, click **Open Anyway**.
4. If it still doesn't appear in the Screen Saver list, try clearing the attributes on the installed bundle:
   ```bash
   sudo xattr -cr "/Library/Screen Savers/F1.saver"
   ```
5. Restart System Settings.

## Development

### Fetching Data
Use `fetch_f1_data.py` to get new race telemetry:
```bash
python fetch_f1_data.py --year 2026 --race Miami --out F1/Resources/miami_2026.json
```

### Building
Run the build script to generate a new `.pkg`:
```bash
./build_fresh_pkg.sh
```

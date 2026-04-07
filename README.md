# Display Control (Windows + Python)

Minimal dark desktop app to control:

- Monitor brightness (DXVA2 / Windows native monitor API)
- System output volume (Windows audio endpoint)

The UI is dark, clean, and lightweight with a simple Apple-like minimalist style.

## Requirements

- Windows 10+
- Python 3.10+

## Install

```bash
python -m pip install -r requirements.txt
```

## Run

```bash
python app.py
```

## Diagnostics

List detected monitor + audio backend:

```bash
python app.py --list
```

Optional monitor targeting:

```bash
python app.py --index 0
python app.py --name cinema
```

## Notes

- Brightness uses DXVA2 because it matched your real monitor readings.
- Volume controls the active display/audio endpoint in Windows.

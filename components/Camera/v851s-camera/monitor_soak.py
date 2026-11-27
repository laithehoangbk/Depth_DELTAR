"""Record concurrent video/ToF health from the local web API (no credentials)."""
import datetime
import json
from pathlib import Path
import time
import urllib.request

DURATION_SECONDS = 1800
INTERVAL_SECONDS = 10
BASE_URL = 'http://127.0.0.1:8515'
OUTPUT = Path(__file__).resolve().parent / 'logs/soak-health.jsonl'


def get(path):
    with urllib.request.urlopen(BASE_URL + path, timeout=3) as response:
        return json.load(response)


def main():
    started = time.monotonic()
    with OUTPUT.open('w') as output:
        while time.monotonic() - started < DURATION_SECONDS:
            record = {'utc': datetime.datetime.now(datetime.timezone.utc).isoformat(), 'elapsed_s': round(time.monotonic() - started, 1)}
            try:
                record['camera'] = get('/api/camera')
                tof = get('/api/status')
                tof.pop('frame', None)
                record['tof'] = tof
            except (OSError, ValueError) as error:
                record['error'] = str(error)
            output.write(json.dumps(record, ensure_ascii=False) + '\n')
            output.flush()
            time.sleep(INTERVAL_SECONDS)


if __name__ == '__main__':
    main()

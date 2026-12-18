"""Run only after successful mapping, using the exact complete mapping JSON."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
import lab_ynyn_physical_delta_check as diagnostic

MAPPING_FILE = r''  # Paste the full successful YNYN_PHYSICAL_DELTA_MAPPING JSON path.

if __name__ == '__main__':
    if not MAPPING_FILE:
        raise RuntimeError('Set MAPPING_FILE; do not bypass the successful-mapping gate')
    diagnostic.main(MAPPING_FILE, __file__)

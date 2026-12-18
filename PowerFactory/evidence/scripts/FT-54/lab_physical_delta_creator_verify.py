"""Configure only the successful baseline JSON path. No model writes."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent))
import lab_physical_delta_creator_readback as reader

BASELINE_FILE = r''

if __name__ == '__main__':
    if not BASELINE_FILE:
        raise RuntimeError('Set the successful PHYSICAL_DELTA_CREATOR_BASELINE JSON path')
    reader.main(BASELINE_FILE,__file__)

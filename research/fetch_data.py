"""Download the price history used by research/backtest.py into research/data (not committed)."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from update_signal import _fetch_one_yf  # noqa: E402

SYMBOLS = {"N225": "^N225", "NDX": "^NDX", "GCF": "GC=F", "USDJPY": "JPY=X", "1579": "1579.T", "1458": "1458.T",
           "1321": "1321.T", "1545": "1545.T", "314A": "314A.T", "1540": "1540.T", "2559": "2559.T",
           "VFINX": "VFINX", "SOX": "^SOX", "SIF": "SI=F", "VUSTX": "VUSTX", "IRX": "^IRX",
           "1655": "1655.T", "2243": "2243.T", "1542": "1542.T", "2869": "2869.T", "2621": "2621.T"}

if __name__ == "__main__":
    out = Path(__file__).parent / "data"
    out.mkdir(exist_ok=True)
    for name, sym in SYMBOLS.items():
        df = _fetch_one_yf(sym, "1996-01-01", "2100-01-01")
        df.rename_axis("Date").to_csv(out / f"{name}.csv")
        print(f"{name}: {len(df)} rows {df.index[0].date()} .. {df.index[-1].date()}, null closes {int(df['Close'].isna().sum())}")

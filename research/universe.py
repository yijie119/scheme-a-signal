"""Check which Tokyo-listed ETFs can really be bought: name, unit price, 60-day traded value, history."""
import sys
import warnings
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import yfinance as yf

warnings.filterwarnings("ignore")
CODES = """1306 1321 1329 1579 1458 1570 1568 1545 2631 2869 2840 1655 1557 2558 2559 2237 2239 1540 314A 1326 1328 2036 1542 1541
1671 1699 1343 1489 1698 1678 1659 1656 2621 1482 2255 2620 1681 1658 2243 2644 200A 1615 1547 1546 2841 2563 2521 1487 2511 1487 1650""".split()


def one(c):
    try:
        t = yf.Ticker(f"{c}.T")
        h = t.history(period="max", auto_adjust=False)
        m = t.history_metadata or {}
        x = h.tail(60)
        return c, (m.get("longName") or m.get("shortName") or "")[:62], round(h.Close.iloc[-1], 1), round((x.Close * x.Volume).median() / 1e8, 2), str(h.index[0].date())
    except Exception as e:
        return c, f"ERR {type(e).__name__}", None, None, None


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as ex:
        d = pd.DataFrame(ex.map(one, dict.fromkeys(CODES)), columns=["code", "name", "price", "日成交額中位(億円)", "since"])
    print(d.to_string(index=False))

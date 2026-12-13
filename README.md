# BTC 5-minute paper tracker

A local-only dashboard that calls UP or DOWN for every 5-minute Bitcoin window and paper-trades the call with a binary payout. No real orders are placed.

## How it works

- **Model (Logistic v2):** an L2-regularized logistic regression on standardized features (recent returns over 1/5/15/60 minutes, taker-buy imbalance, range position, range size). It is refitted on the last 30 days of Binance BTC/USDT 1-minute candles before every call, using only bars up to two minutes before the window opens.
- **Lock:** the call is locked 4–55 seconds before the window opens and is never replaced.
- **Skip rule:** if the model is between 48% and 52%, no bet is placed. Skipped windows are still recorded with what BTC did and whether the model's lean would have won.
- **Settlement:** each window is judged on BTC/USD. The price is the median of Coinbase, Kraken and Gemini at the window open and close, which tracks the starting price Phantom shows within a few dollars. UP wins if the close is at least the starting price. If the USD sources are unavailable for 30 minutes, it falls back to Binance and logs that.
- **Payout:** binary. A correct call pays back double the 1,000 USDT stake (+1,000). A wrong call pays nothing (−1,000).

## Run

Requires Python 3.12 (standard library only for the tracker).

```
Open Dashboard.cmd     # starts server.py and opens http://127.0.0.1:8766/
Stop Tracker.cmd       # asks the server to stop
python -B -m unittest test_tracker
```

On macOS or Linux, use the launcher directly:

```
python3 -B launcher.py        # starts the server and opens http://127.0.0.1:8766/
python3 -B launcher.py stop   # asks the server to stop
```

Runtime state (`journal.sqlite3`, `tracker.log`, `running.pid`) stays local and is git-ignored.

## Research scripts (`research/`)

Need `numpy` and `scikit-learn`: `pip install -r research/requirements.txt`.

- `fetch.py [days]`: downloads BTC/USDT 1-minute candles from Binance public data into `minutes.npy`.
- `backtest.py`: walk-forward backtest of candidate models with the binary payout. Days 0–30 are warm-up, 30–75 development, 75–90 holdout.
- `compare.py`: compares the current window's starting price across exchanges.

## Changes and why

| Change | Why | Tested |
|---|---|---|
| Binary payout (+stake / −stake) instead of a fee-charged spot trade | The target market pays double or nothing; the old P&L showed a loss on some correct calls | Unit tests for correct, wrong and unchanged windows |
| Logistic v2: 30-day history, fully fitted, skip between 48% and 52% | The 5-day, 24-step model barely moved from 50%. In the 90-day backtest the current model hit 50.9–51.6%; v2 hit 53.2% on development and 54.0% on the 15-day holdout (2,360 bets) | Fit matches scikit-learn to 6 decimals on real windows; walk-forward backtest; skip unit test |
| USD median settlement, unchanged price counts as UP | Binance BTC/USDT ran about $40 above the USD price Phantom uses (46,940.88 vs Phantom's 46,897.59 at one window open; the USD median was 46,900.10) | Live comparison across exchanges; unit tests |
| Skipped windows saved and shown in Results | Skips were lost on restart, and a skip could look like it earned the P&L of the previous bet settling | Unit test that skips carry no P&L; checked on the live dashboard |
| `launcher.py` works on macOS/Linux | `subprocess.CREATE_NO_WINDOW` only exists on Windows, so the launcher crashed elsewhere | Compiles; Windows behaviour unchanged; not run on macOS/Linux |
| Per-model breakdown on the Results page | Totals mixed Logistic v1 and v2 calls, so v2 could not be judged on its own | Unit test for the breakdown; checked against the real journal (v1 4/8, v2 11/19) |
| Dashboard labels name both price sources | Header and footer still said Binance BTC/USDT after settlement moved to the USD median | Labels checked against `server.py` |
| `research/compare.py` Bybit fix | The Bybit row printed one character of the timestamp instead of the opening price | Ran live: Bybit 48,491.90 vs Binance 48,490.39 |
| Tests for the USD settlement price | `usd_price` had no tests | Median, unfinished minute and single-source cases; 9 tests pass |
| Launcher recognises any tracker version | It only accepted exactly "Logistic v2", so a version bump would break Start/Stop | Compiles; check returns true for v2/v3, false otherwise |

## Limits

- Five-minute BTC direction is close to a coin flip. A 54% backtest hit rate is a small edge and can fade.
- Real markets charge more than 50 cents for a 1-dollar payout plus fees, which can wipe out a small edge.
- The USD median is not Phantom's exact feed, so windows that move only a few dollars can settle differently.

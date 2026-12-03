"""일봉 데이터 캐시. 같은 날 다시 돌리면 API를 거의 안 부릅니다."""
from __future__ import annotations

import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd


class HistoryStore:
    def __init__(self, client, data_dir="data", fresh_minutes: int = 30):
        self.client = client
        self.dir = Path(data_dir) / "ohlcv"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.meta_path = self.dir / "_meta.json"
        self.fresh = fresh_minutes * 60
        self._lock = threading.Lock()
        try:
            self.meta = json.loads(self.meta_path.read_text(encoding="utf-8"))
        except Exception:
            self.meta = {}

    def _save_meta(self):
        with self._lock:
            self.meta_path.write_text(json.dumps(self.meta), encoding="utf-8")

    def _fetch_range(self, code, start: date, end: date) -> pd.DataFrame:
        """최대 100건씩 끊어서 과거로 거슬러 올라가며 받기."""
        parts = []
        cur_end = end
        for _ in range(30):
            df = self.client.daily_chart(code, start.strftime("%Y%m%d"), cur_end.strftime("%Y%m%d"))
            if df.empty:
                break
            parts.append(df)
            oldest = df.index.min().date()
            if len(df) < 100 or oldest <= start:
                break
            cur_end = oldest - timedelta(days=1)
        if not parts:
            return pd.DataFrame()
        out = pd.concat(parts)
        return out[~out.index.duplicated(keep="last")].sort_index()

    def get(self, code: str, trading_days: int = 100, force: bool = False) -> pd.DataFrame:
        need_start = date.today() - timedelta(days=int(trading_days * 1.45) + 10)
        path = self.dir / f"{code}.pkl"
        m = self.meta.get(code, {})
        cached = pd.read_pickle(path) if path.exists() else pd.DataFrame()
        recent = (time.time() - m.get("fetched", 0)) < self.fresh
        covered = m.get("from", "99999999") <= need_start.strftime("%Y%m%d")
        if not cached.empty and recent and covered and not force:
            return cached

        parts = [cached] if not cached.empty else []
        if cached.empty:
            parts.append(self._fetch_range(code, need_start, date.today()))
        else:
            # 최신 구간 갱신 (마지막 날 포함해 다시 받음 → 장중 데이터 갱신)
            parts.append(self._fetch_range(code, cached.index.max().date(), date.today()))
            if not covered:
                parts.append(self._fetch_range(code, need_start, cached.index.min().date()))
        parts = [p for p in parts if not p.empty]
        if not parts:
            return pd.DataFrame()
        df = pd.concat(parts)
        df = df[~df.index.duplicated(keep="last")].sort_index()
        df.to_pickle(path)
        with self._lock:
            self.meta[code] = {
                "fetched": time.time(),
                "from": min(m.get("from", "99999999"), need_start.strftime("%Y%m%d")),
            }
        return df

    def get_many(self, codes, trading_days=100, force=False, progress=None, workers=6):
        out, errors = {}, {}
        done = 0
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(self.get, c, trading_days, force): c for c in codes}
            for f in as_completed(futs):
                c = futs[f]
                try:
                    df = f.result()
                    if not df.empty:
                        out[c] = df
                except Exception as e:  # 한 종목 실패가 전체를 멈추지 않게
                    errors[c] = str(e)
                done += 1
                if progress and (done % 10 == 0 or done == len(futs)):
                    progress(done, len(futs))
        self._save_meta()
        return out, errors

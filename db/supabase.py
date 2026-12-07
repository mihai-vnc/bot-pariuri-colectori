"""Scriere în Supabase prin API-ul REST (PostgREST), cu cheia service role.

Fără dependențe externe (urllib). Cheile vin din variabilele de mediu
SUPABASE_URL și SUPABASE_SERVICE_ROLE_KEY (secrete în GitHub Actions); nu se pun în cod.
"""
from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request


class SupabaseError(RuntimeError):
    pass


class Supabase:
    def __init__(self, url: str | None = None, key: str | None = None):
        self.url = (url or os.environ.get("SUPABASE_URL") or "").rstrip("/")
        self.key = key or os.environ.get("SUPABASE_SERVICE_ROLE_KEY") or ""
        if not self.url or not self.key:
            raise SupabaseError("Lipsesc SUPABASE_URL sau SUPABASE_SERVICE_ROLE_KEY")

    def _request(self, method: str, table: str, params: dict | None = None,
                 body=None, prefer: str | None = None, retries: int = 3):
        qs = urllib.parse.urlencode(params or {}, safe=",.()*:")
        url = f"{self.url}/rest/v1/{table}" + (f"?{qs}" if qs else "")
        headers = {
            "apikey": self.key,
            "Authorization": f"Bearer {self.key}",
            "Content-Type": "application/json",
        }
        if prefer:
            headers["Prefer"] = prefer
        data = json.dumps(body, default=str).encode() if body is not None else None
        for attempt in range(retries):
            req = urllib.request.Request(url, data=data, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    raw = resp.read()
                    return json.loads(raw) if raw else None
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:500]
                if e.code >= 500 and attempt < retries - 1:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise SupabaseError(f"{method} {table}: HTTP {e.code} {detail}") from None
            except urllib.error.URLError as e:
                if attempt < retries - 1:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise SupabaseError(f"{method} {table}: {e.reason}") from None

    # --- operații generice -----------------------------------------------------
    def select(self, table: str, params: dict) -> list[dict]:
        return self._request("GET", table, params) or []

    def upsert(self, table: str, rows, on_conflict: str, returning: bool = True,
               ignore_duplicates: bool = False) -> list[dict]:
        if isinstance(rows, dict):
            rows = [rows]
        if not rows:
            return []
        res = "ignore-duplicates" if ignore_duplicates else "merge-duplicates"
        prefer = f"resolution={res},return={'representation' if returning else 'minimal'}"
        return self._request("POST", table, {"on_conflict": on_conflict}, rows, prefer) or []

    def insert(self, table: str, rows, returning: bool = True) -> list[dict]:
        prefer = f"return={'representation' if returning else 'minimal'}"
        return self._request("POST", table, None, rows, prefer) or []

    def update(self, table: str, filters: dict, values: dict) -> None:
        self._request("PATCH", table, filters, values, "return=minimal")

    def delete(self, table: str, filters: dict) -> None:
        self._request("DELETE", table, filters, None, "return=minimal")

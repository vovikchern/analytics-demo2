# -*- coding: utf-8 -*-
"""common.py — общие компоненты скриптов: клиент NocoDB и хелперы.

Используется скриптами scripts/*.py; при запуске из python_worker каталог
скриптов доступен в sys.path, поэтому `from common import ...` работает без
дополнительной настройки.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request

PAGE_LIMIT = 500


class Noco:
    """Минимальный клиент NocoDB с fallback между v2 и v1 API."""

    def __init__(self, base_url=None, token=None, base_title=None):
        self.base_url = (
            base_url if base_url is not None else os.environ.get("NOCODB_URL", "")
        ).rstrip("/")
        self.token = token if token is not None else os.environ.get("NOCODB_TOKEN", "")
        self.base_title = base_title or os.environ.get("NOCODB_BASE", "Demo-Portal")
        self.base_id = None
        self.tables = {}  # title -> table id

    def request(self, method, path, params=None, body=None):
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        data = json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(url, data=data, method=method)
        req.add_header("xc-token", self.token)
        req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            raise RuntimeError(f"NocoDB {method} {path} -> HTTP {e.code}: {detail}")

    def connect(self, required=None):
        bases = self.request("GET", "/api/v2/meta/bases")
        found = None
        for b in bases.get("list", []):
            if (b.get("title") or "").lower() == self.base_title.lower():
                found = b
                break
        if not found:
            titles = [b.get("title") for b in bases.get("list", [])]
            raise RuntimeError(f"Base '{self.base_title}' not found. Bases: {titles}")
        self.base_id = found["id"]
        meta = self.request("GET", f"/api/v2/meta/bases/{self.base_id}/tables")
        for t in meta.get("list", []):
            self.tables[t["title"]] = t["id"]
        if required:
            missing = [t for t in required if t not in self.tables]
            if missing:
                raise RuntimeError(
                    f"Tables not found in base '{self.base_title}': {missing}")
        return self

    def _try(self, variants):
        """Пробует варианты эндпоинтов по очереди (разные версии NocoDB).
        variants: [(method, path, params, body), ...]; 404/405 -> следующий вариант."""
        last_err = None
        for method, path, params, body in variants:
            try:
                return self.request(method, path, params=params, body=body)
            except RuntimeError as e:
                last_err = e
                if "HTTP 404" in str(e) or "HTTP 405" in str(e):
                    continue
                raise
        raise last_err

    def list_rows(self, table_title, where=None):
        tid = self.tables[table_title]
        rows, offset = [], 0
        while True:
            params = {"limit": PAGE_LIMIT, "offset": offset}
            if where:
                params["where"] = where
            list_body = {"limit": PAGE_LIMIT, "offset": offset}
            if where:
                list_body["where"] = where
            resp = self._try([
                ("GET", f"/api/v2/tables/{tid}/rows", params, None),
                ("POST", f"/api/v2/tables/{tid}/rows/list", None, list_body),
                ("GET", f"/api/v1/db/data/v1/{self.base_id}/{tid}", params, None),
            ])
            if isinstance(resp, list):          # старый v1: голый массив
                chunk, page_info = resp, {}
            else:
                chunk = resp.get("list", [])
                page_info = resp.get("pageInfo", {})
            rows.extend(chunk)
            is_last = page_info.get("isLastPage", len(chunk) < PAGE_LIMIT)
            if is_last or not chunk:
                break
            offset = page_info.get("offset", offset + PAGE_LIMIT)
        return rows

    def update_row(self, table_title, row_id, fields):
        tid = self.tables[table_title]
        self._try([
            ("PATCH", f"/api/v2/tables/{tid}/rows/{row_id}", None, fields),
            ("PATCH", f"/api/v1/db/data/v1/{self.base_id}/{tid}/{row_id}", None, fields),
        ])

    def delete_row(self, table_title, row_id):
        tid = self.tables[table_title]
        self._try([
            ("DELETE", f"/api/v2/tables/{tid}/rows/{row_id}", None, None),
            ("DELETE", f"/api/v2/tables/{tid}/rows", None, {"Id": [row_id]}),
            ("DELETE", f"/api/v1/db/data/v1/{self.base_id}/{tid}/{row_id}", None, None),
        ])

    def insert_row(self, table_title, fields):
        tid = self.tables[table_title]
        self._try([
            ("POST", f"/api/v2/tables/{tid}/rows", None, fields),
            ("POST", f"/api/v1/db/data/v1/{self.base_id}/{tid}", None, fields),
        ])

    def insert_rows(self, table_title, rows):
        if not rows:
            return 0
        tid = self.tables[table_title]
        written = 0
        for i in range(0, len(rows), 100):
            batch = rows[i:i + 100]
            try:
                self.request("POST", f"/api/v2/tables/{tid}/rows", body=batch)
            except RuntimeError as e:
                if "HTTP 404" in str(e) or "HTTP 405" in str(e):
                    for r in batch:   # v1: по одной строке
                        self.request("POST",
                                     f"/api/v1/db/data/v1/{self.base_id}/{tid}", body=r)
                else:
                    raise
            written += len(batch)
        return written


def fields_of(row):
    """Строки NocoDB: v2 — плоские поля, v1 — обёртка {"Id":..,"fields":{...}}."""
    f = row.get("fields", row)
    return {k: v for k, v in f.items() if not k.startswith("__")}


def row_id_of(row):
    return row.get("Id") if isinstance(row, dict) else None


def norm(s):
    """нижний регистр, без точек и пробелов: 'ДОГ.№ 101' -> 'дог№101'"""
    return (s or "").lower().replace(".", "").replace(" ", "").replace("\u00a0", "")


def num(v):
    return v if isinstance(v, (int, float)) else 0.0


def ok(data):
    return {"status": "success", "data": data}


def err(code, message):
    return {"status": "error", "message": message, "code": code}

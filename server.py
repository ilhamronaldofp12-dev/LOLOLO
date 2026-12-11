#!/usr/bin/env python3
"""
TA 2028 — Integrated Contract Management System (Local Laptop Server)
Python 3 + SQLite + Google Sheets API (Service Account)
"""
import hashlib
import json
import os
import sqlite3
import threading
import time
import urllib.parse
import uuid
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "data" / "ta2028_local.db"
SEED_PATH = BASE_DIR / "data" / "contracts_rev_seed.json"
SERVICE_ACCOUNT_PATH = BASE_DIR / "service_account.json"
PUBLIC_DIR = BASE_DIR / "public"
PORT = int(os.environ.get("PORT", "8080"))
REQUIRED_TAB = "Monitoring Kontrak jasa TA Rev."

STAGES = [
    ("kirim_co", 19, 20), ("prebid", 21, 22), ("pemasukan_penawaran", 23, 24),
    ("evaluasi_sampul_1", 25, 26), ("open_bid", 27, 28), ("evaluasi_sampul_2", 29, 30),
    ("negosiasi", 31, 32), ("lhpp", 33, 34), ("pengumuman_pemenang", 35, 36),
    ("penetapan_pemenang", 37, 38), ("sp3mk", 39, 40), ("spb", 41, 42),
]


def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = get_db()
    cur = conn.cursor()
    cur.executescript("""
        CREATE TABLE IF NOT EXISTS contracts (
            id TEXT PRIMARY KEY,
            no INTEGER NOT NULL,
            excel_row INTEGER,
            judul_kontrak TEXT NOT NULL,
            planner TEXT DEFAULT '',
            group_kontrak TEXT DEFAULT '',
            metode_pengadaan TEXT DEFAULT '',
            durasi_material TEXT DEFAULT '',
            disiplin TEXT DEFAULT '',
            sub_bidang TEXT DEFAULT '',
            documents_json TEXT NOT NULL,
            nota_dinas TEXT DEFAULT '',
            status_plan TEXT DEFAULT '',
            keterangan TEXT DEFAULT '',
            milestones_json TEXT NOT NULL,
            status_tender TEXT DEFAULT '',
            data_anomalies_json TEXT NOT NULL DEFAULT '[]',
            content_hash TEXT DEFAULT '',
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit_logs (
            id TEXT PRIMARY KEY,
            timestamp TEXT NOT NULL,
            actor TEXT NOT NULL,
            role TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS sync_backups (
            id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            label TEXT NOT NULL,
            snapshot_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS gs_config (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            spreadsheet_id TEXT DEFAULT '',
            spreadsheet_name TEXT DEFAULT '',
            connected INTEGER DEFAULT 0,
            last_sync TEXT DEFAULT '',
            last_direction TEXT DEFAULT 'NONE',
            frequency TEXT DEFAULT 'MANUAL'
        );
    """)
    cur.execute("INSERT OR IGNORE INTO gs_config (id) VALUES (1)")
    count = cur.execute("SELECT COUNT(*) FROM contracts").fetchone()[0]
    if count == 0 and SEED_PATH.exists():
        seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
        now = datetime.now().isoformat()
        for r in seed:
            cur.execute("""
                INSERT INTO contracts (
                    id, no, excel_row, judul_kontrak, planner, group_kontrak,
                    metode_pengadaan, durasi_material, disiplin, sub_bidang,
                    documents_json, nota_dinas, status_plan, keterangan,
                    milestones_json, status_tender, data_anomalies_json, content_hash, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                r["id"], r["no"], r.get("excel_row"), r["judul_kontrak"],
                r.get("planner", ""), r.get("group_kontrak", ""),
                r.get("metode_pengadaan", ""), str(r.get("durasi_material", "")),
                r.get("disiplin", ""), r.get("sub_bidang", ""),
                json.dumps(r.get("documents", {}), ensure_ascii=False),
                r.get("nota_dinas", ""), r.get("status_plan", ""), r.get("keterangan", ""),
                json.dumps(r.get("milestones", {}), ensure_ascii=False),
                r.get("status_tender", ""),
                json.dumps(r.get("data_anomalies", []), ensure_ascii=False),
                "", now
            ))
        cur.execute(
            "INSERT INTO audit_logs (id, timestamp, actor, role, action, details) VALUES (?, ?, ?, ?, ?, ?)",
            (str(uuid.uuid4()), now, "Local ETL", "Administrator", "INITIAL_SEED",
             f"Seeded {len(seed)} records from Monitoring Kontrak jasa TA Rev. into SQLite.")
        )
        conn.commit()
    conn.close()


def get_sheets_service():
    if not SERVICE_ACCOUNT_PATH.exists():
        raise FileNotFoundError("File service_account.json tidak ditemukan di folder server.")
    from google.oauth2 import service_account
    from googleapiclient.discovery import build
    creds = service_account.Credentials.from_service_account_file(
        str(SERVICE_ACCOUNT_PATH),
        scopes=["https://www.googleapis.com/auth/spreadsheets"]
    )
    return build("sheets", "v4", credentials=creds, cache_discovery=False)


def row_to_contract(row):
    return {
        "id": row["id"],
        "no": row["no"],
        "excel_row": row["excel_row"],
        "judul_kontrak": row["judul_kontrak"],
        "planner": row["planner"],
        "group_kontrak": row["group_kontrak"],
        "metode_pengadaan": row["metode_pengadaan"],
        "durasi_material": row["durasi_material"],
        "disiplin": row["disiplin"],
        "sub_bidang": row["sub_bidang"],
        "documents": json.loads(row["documents_json"]),
        "nota_dinas": row["nota_dinas"],
        "status_plan": row["status_plan"],
        "keterangan": row["keterangan"],
        "milestones": json.loads(row["milestones_json"]),
        "status_tender": row["status_tender"],
        "data_anomalies": json.loads(row["data_anomalies_json"]),
    }


def contract_to_sheet_row(c):
    docs = c.get("documents", {})
    ms = c.get("milestones", {})
    row = [
        c.get("no", ""), c.get("judul_kontrak", ""), c.get("planner", ""),
        c.get("group_kontrak", ""), c.get("metode_pengadaan", ""), c.get("durasi_material", ""),
        c.get("disiplin", ""), c.get("sub_bidang", ""),
        docs.get("WO", ""), docs.get("RKS", ""), docs.get("RAB", ""), docs.get("TKDN", ""),
        docs.get("PAKTA_INTEGRITAS", ""), docs.get("PR", ""), docs.get("RAM", ""), docs.get("TOR", ""),
        c.get("nota_dinas", ""), c.get("status_plan", ""), c.get("keterangan", "")
    ]
    for key, _, _ in STAGES:
        m = ms.get(key, {})
        row.append(m.get("target") or "")
        row.append(m.get("actual") or "")
    row.append(c.get("status_tender", ""))
    return row


def push_contract_to_sheets(c):
    conn = get_db()
    cfg = conn.execute("SELECT * FROM gs_config WHERE id=1").fetchone()
    conn.close()
    if not cfg or not cfg["connected"] or not cfg["spreadsheet_id"] or not SERVICE_ACCOUNT_PATH.exists():
        return False
    excel_row = c.get("excel_row")
    if not excel_row:
        return False
    svc = get_sheets_service()
    rng = f"'{REQUIRED_TAB}'!A{excel_row}:AR{excel_row}"
    svc.spreadsheets().values().update(
        spreadsheetId=cfg["spreadsheet_id"],
        range=rng,
        valueInputOption="USER_ENTERED",
        body={"values": [contract_to_sheet_row(c)]}
    ).execute()
    return True


class TA2028Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC_DIR), **kwargs)

    def send_json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        length = int(self.headers.get("Content-Length", "0"))
        return json.loads(self.rfile.read(length).decode("utf-8")) if length else {}

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/api/contracts":
            conn = get_db()
            rows = conn.execute("SELECT * FROM contracts ORDER BY no ASC").fetchall()
            logs = conn.execute("SELECT * FROM audit_logs ORDER BY timestamp DESC LIMIT 100").fetchall()
            cfg = dict(conn.execute("SELECT * FROM gs_config WHERE id=1").fetchone())
            conn.close()
            return self.send_json(200, {
                "contracts": [row_to_contract(r) for r in rows],
                "auditLogs": [dict(l) for l in logs],
                "gsConfig": {
                    "spreadsheetId": cfg["spreadsheet_id"],
                    "spreadsheetName": cfg["spreadsheet_name"],
                    "connected": bool(cfg["connected"]),
                    "lastSync": cfg["last_sync"] or datetime.now().isoformat(),
                    "lastDirection": cfg["last_direction"]
                }
            })
        return super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        body = self.read_json()
        now = datetime.now().isoformat()

        if parsed.path == "/api/contracts":
            c = body.get("contract", {})
            role = body.get("role", "Administrator")
            conn = get_db()
            conn.execute("""
                INSERT INTO contracts (
                    id, no, excel_row, judul_kontrak, planner, group_kontrak,
                    metode_pengadaan, durasi_material, disiplin, sub_bidang,
                    documents_json, nota_dinas, status_plan, keterangan,
                    milestones_json, status_tender, data_anomalies_json, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '[]', ?)
            """, (
                c["id"], c["no"], c.get("excel_row"), c["judul_kontrak"],
                c.get("planner", ""), c.get("group_kontrak", ""), c.get("metode_pengadaan", ""),
                str(c.get("durasi_material", "")), c.get("disiplin", ""), c.get("sub_bidang", ""),
                json.dumps(c.get("documents", {}), ensure_ascii=False), c.get("nota_dinas", ""),
                c.get("status_plan", ""), c.get("keterangan", ""),
                json.dumps(c.get("milestones", {}), ensure_ascii=False), c.get("status_tender", ""), now
            ))
            conn.execute(
                "INSERT INTO audit_logs (id, timestamp, actor, role, action, details) VALUES (?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), now, role + " User", role, "CREATE_CONTRACT", f"Created NO {c.get('no')}")
            )
            conn.commit()
            conn.close()
            return self.send_json(201, {"status": "created"})

        if parsed.path == "/api/sheets/test":
            sid = body.get("spreadsheetId", "").strip()
            if not sid:
                return self.send_json(400, {"error": "Spreadsheet ID wajib diisi."})
            try:
                svc = get_sheets_service()
                meta = svc.spreadsheets().get(spreadsheetId=sid).execute()
                title = meta.get("properties", {}).get("title", sid)
                tabs = [s["properties"]["title"] for s in meta.get("sheets", [])]
                if REQUIRED_TAB not in tabs:
                    return self.send_json(400, {"error": f'Tab "{REQUIRED_TAB}" tidak ditemukan di Spreadsheet.'})
                vals = svc.spreadsheets().values().get(spreadsheetId=sid, range=f"'{REQUIRED_TAB}'!A4:A").execute().get("values", [])
                conn = get_db()
                conn.execute("UPDATE gs_config SET spreadsheet_id=?, spreadsheet_name=?, connected=1 WHERE id=1", (sid, title))
                conn.commit()
                conn.close()
                return self.send_json(200, {"spreadsheetName": title, "tabName": REQUIRED_TAB, "rowCount": len(vals)})
            except Exception as e:
                return self.send_json(500, {"error": str(e)})

        if parsed.path == "/api/sheets/sync":
            sid = body.get("spreadsheetId", "").strip()
            role = body.get("role", "Administrator")
            try:
                svc = get_sheets_service()
                res = svc.spreadsheets().values().get(spreadsheetId=sid, range=f"'{REQUIRED_TAB}'!A4:AR").execute()
                rows = res.get("values", [])
                conn = get_db()
                # Backup before sync
                existing_rows = [row_to_contract(r) for r in conn.execute("SELECT * FROM contracts").fetchall()]
                conn.execute("INSERT INTO sync_backups (id, created_at, label, snapshot_json) VALUES (?, ?, ?, ?)",
                             (str(uuid.uuid4()), now, "Pre-GoogleSheets-Sync", json.dumps(existing_rows, ensure_ascii=False)))

                by_no = {int(r["no"]): r for r in existing_rows if str(r["no"]).isdigit()}
                pulled, added = 0, 0
                for idx, r in enumerate(rows):
                    if len(r) < 2 or not str(r[0]).strip().isdigit():
                        continue
                    no_val = int(str(r[0]).strip())
                    excel_row = idx + 4
                    def cell(i): return str(r[i]).strip() if i < len(r) and r[i] is not None else ""
                    docs = {"WO": cell(8), "RKS": cell(9), "RAB": cell(10), "TKDN": cell(11),
                            "PAKTA_INTEGRITAS": cell(12), "PR": cell(13), "RAM": cell(14), "TOR": cell(15)}
                    ms = {k: {"target": cell(tc) or None, "actual": cell(ac) or None} for k, tc, ac in STAGES}
                    if no_val in by_no:
                        cid = by_no[no_val]["id"]
                        conn.execute("""
                            UPDATE contracts SET excel_row=?, judul_kontrak=?, planner=?, group_kontrak=?,
                            metode_pengadaan=?, durasi_material=?, disiplin=?, sub_bidang=?,
                            documents_json=?, nota_dinas=?, status_plan=?, keterangan=?,
                            milestones_json=?, status_tender=?, updated_at=? WHERE id=?
                        """, (excel_row, cell(1), cell(2), cell(3), cell(4), cell(5), cell(6), cell(7),
                              json.dumps(docs, ensure_ascii=False), cell(16), cell(17), cell(18),
                              json.dumps(ms, ensure_ascii=False), cell(43), now, cid))
                        pulled += 1
                    else:
                        conn.execute("""
                            INSERT INTO contracts (id, no, excel_row, judul_kontrak, planner, group_kontrak,
                            metode_pengadaan, durasi_material, disiplin, sub_bidang, documents_json,
                            nota_dinas, status_plan, keterangan, milestones_json, status_tender, updated_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """, (str(uuid.uuid4()), no_val, excel_row, cell(1), cell(2), cell(3), cell(4), cell(5),
                              cell(6), cell(7), json.dumps(docs, ensure_ascii=False), cell(16), cell(17),
                              cell(18), json.dumps(ms, ensure_ascii=False), cell(43), now))
                        added += 1

                conn.execute("UPDATE gs_config SET last_sync=?, last_direction='TWO_WAY_RECONCILED', connected=1 WHERE id=1", (now,))
                conn.execute("INSERT INTO audit_logs (id, timestamp, actor, role, action, details) VALUES (?, ?, ?, ?, ?, ?)",
                             (str(uuid.uuid4()), now, role + " User", role, "GOOGLE_SHEETS_SYNC", f"Synced {pulled} updated, {added} added from Google Sheets."))
                conn.commit()
                conn.close()
                return self.send_json(200, {"pulled": pulled, "pushed": 0, "added": added})
            except Exception as e:
                return self.send_json(500, {"error": str(e)})

        return self.send_json(404, {"error": "Not found"})

    def do_PUT(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/api/contracts/"):
            cid = urllib.parse.unquote(parsed.path.split("/api/contracts/")[1])
            body = self.read_json()
            c = body.get("contract", {})
            role = body.get("role", "Administrator")
            now = datetime.now().isoformat()
            conn = get_db()
            conn.execute("""
                UPDATE contracts SET
                    planner=?, group_kontrak=?, metode_pengadaan=?, durasi_material=?,
                    disiplin=?, sub_bidang=?, documents_json=?, nota_dinas=?,
                    status_plan=?, keterangan=?, milestones_json=?, status_tender=?, updated_at=?
                WHERE id=?
            """, (
                c.get("planner", ""), c.get("group_kontrak", ""), c.get("metode_pengadaan", ""),
                str(c.get("durasi_material", "")), c.get("disiplin", ""), c.get("sub_bidang", ""),
                json.dumps(c.get("documents", {}), ensure_ascii=False),
                c.get("nota_dinas", ""), c.get("status_plan", ""), c.get("keterangan", ""),
                json.dumps(c.get("milestones", {}), ensure_ascii=False),
                c.get("status_tender", ""), now, cid
            ))
            conn.execute(
                "INSERT INTO audit_logs (id, timestamp, actor, role, action, details) VALUES (?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), now, role + " User", role, "UPDATE_CONTRACT", f"Updated NO {c.get('no')}")
            )
            conn.commit()
            conn.close()
            pushed = False
            try:
                pushed = push_contract_to_sheets(c)
            except Exception as e:
                print("[Sheets Push Warning]", e)
            return self.send_json(200, {"status": "updated", "sheetsPushed": pushed})
        return self.send_json(404, {"error": "Not found"})

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path.startswith("/api/contracts/"):
            cid = urllib.parse.unquote(parsed.path.split("/api/contracts/")[1])
            body = self.read_json()
            role = body.get("role", "Administrator")
            now = datetime.now().isoformat()
            conn = get_db()
            conn.execute("DELETE FROM contracts WHERE id=?", (cid,))
            conn.execute(
                "INSERT INTO audit_logs (id, timestamp, actor, role, action, details) VALUES (?, ?, ?, ?, ?, ?)",
                (str(uuid.uuid4()), now, role + " User", role, "DELETE_CONTRACT", f"Deleted contract {cid}")
            )
            conn.commit()
            conn.close()
            return self.send_json(200, {"status": "deleted"})
        return self.send_json(404, {"error": "Not found"})


if __name__ == "__main__":
    init_db()
    print(f"=======================================================")
    print(f" TA 2028 ICMS Local Server + Google Sheets Sync")
    print(f" URL: http://localhost:{PORT}")
    print(f" Service Account: {'TERDETEKSI' if SERVICE_ACCOUNT_PATH.exists() else 'Belum ada (letakkan service_account.json di folder ini)'}")
    print(f"=======================================================")
    ThreadingHTTPServer(("127.0.0.1", PORT), TA2028Handler).serve_forever()

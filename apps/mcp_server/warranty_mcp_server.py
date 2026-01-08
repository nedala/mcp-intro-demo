"""
warranty_mcp_server.py
FastMCP (v2) server demo: Warranty claim orchestration for a computer monitor.

Transports
- STDIO (default):        python warranty_mcp_server.py
- Streamable HTTP:        fastmcp run warranty_mcp_server.py:mcp --transport http --port 8000
- Legacy SSE (if needed): fastmcp run warranty_mcp_server.py:mcp --transport sse --port 8000

Notes
- Streamable HTTP is the current MCP transport; legacy SSE existed in older protocol revisions.
- IMPORTANT (FastMCP v2): do not call @mcp.tool() wrappers from other Python functions.
  Put business logic in *_impl functions and have tool wrappers call those.
"""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
import string
import uuid
import inspect
import functools
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

from fastmcp import FastMCP

from llama_index.llms.ollama import Ollama
from llama_index.core.llms import ChatMessage
from pydantic import BaseModel


DB_PATH = os.environ.get("WARRANTY_DEMO_DB", "warranty_demo.sqlite3")

DEMO_NOW = datetime(2026, 1, 7, 16, 0, 0, tzinfo=timezone.utc)

mcp = FastMCP(name="WarrantyOrchestratorDemo")


# ----------------------------
# Helpers
# ----------------------------

# ----------------------------
# Tool-call metadata tolerance (n8n injects toolCallId/sessionId/id)
# ----------------------------

_MCP_META_KEYS = ("toolCallId", "sessionId", "id")

def allow_mcp_meta(fn):
    """Decorator that expands a tool function's signature to accept common MCP metadata.

    Some MCP clients (notably n8n) inject routing metadata like toolCallId/sessionId/id into
    the same JSON object as tool parameters. FastMCP validates inputs against the function
    signature before calling it, so we extend the signature to accept those fields and
    then drop them before delegating to the real implementation.
    """
    orig_sig = inspect.signature(fn)

    # Add optional metadata params if not already present
    params = list(orig_sig.parameters.values())
    existing = set(orig_sig.parameters.keys())

    for name in _MCP_META_KEYS:
        if name in existing:
            continue
        params.append(
            inspect.Parameter(
                name,
                kind=inspect.Parameter.KEYWORD_ONLY,
                default=None,
                annotation=Optional[str],
            )
        )

    new_sig = orig_sig.replace(parameters=params)

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        # Drop metadata keys (and any unknown extras just in case)
        for k in _MCP_META_KEYS:
            kwargs.pop(k, None)
        return fn(*args, **kwargs)

    # Ensure annotations include the injected meta keys so Pydantic schema generation succeeds.
    wrapper.__annotations__ = dict(getattr(fn, "__annotations__", {}))
    for _k in _MCP_META_KEYS:
        wrapper.__annotations__.setdefault(_k, Optional[str])
    wrapper.__signature__ = new_sig
    return wrapper


def _utc_now() -> datetime:
    return DEMO_NOW


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _parse_date(s: str) -> Optional[datetime]:
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d", "%m/%d/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(s, fmt).replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return None


def _haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 3958.7613
    p = math.pi / 180.0
    dlat = (lat2 - lat1) * p
    dlon = (lon2 - lon1) * p
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(lat1 * p) * math.cos(lat2 * p) * math.sin(dlon / 2) ** 2
    )
    c = 2 * math.asin(min(1.0, math.sqrt(a)))
    return R * c


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _make_case_id() -> str:
    now = _utc_now()
    suffix = uuid.uuid4().hex[:4].upper()
    return f"CASE-{now.strftime('%Y%m%d')}-{now.strftime('%H%M%S')}-{suffix}"


def _make_shipment_id() -> str:
    now = _utc_now()
    suffix = uuid.uuid4().hex[:4].upper()
    return f"SHP-{now.strftime('%Y%m%d')}-{now.strftime('%H%M%S')}-{suffix}"


def _make_tracking() -> str:
    # Not real; for demo only
    prefix = "1Z"
    mid = "".join(re.findall(r"[A-Z0-9]", "DEMO"))  # "DEMO"
    rnd = "".join(__import__("random").choices(string.ascii_uppercase + string.digits, k=12))
    return f"{prefix}{mid}{rnd}"


def _init_db() -> None:
    conn = _connect()
    cur = conn.cursor()

    cur.executescript(
        """
        PRAGMA foreign_keys = ON;

        CREATE TABLE IF NOT EXISTS customers (
            customer_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            phone TEXT,
            street TEXT,
            city TEXT,
            state TEXT,
            zip TEXT
        );

        CREATE TABLE IF NOT EXISTS products (
            sku TEXT PRIMARY KEY,
            brand TEXT NOT NULL,
            model TEXT NOT NULL,
            category TEXT NOT NULL,
            warranty_months INTEGER NOT NULL
        );

        CREATE TABLE IF NOT EXISTS sales (
            sale_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL REFERENCES customers(customer_id),
            sku TEXT NOT NULL REFERENCES products(sku),
            serial TEXT NOT NULL UNIQUE,
            purchase_date TEXT NOT NULL,
            channel TEXT,
            price_usd REAL
        );

        CREATE TABLE IF NOT EXISTS warehouses (
            warehouse_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            city TEXT NOT NULL,
            state TEXT NOT NULL,
            zip TEXT NOT NULL,
            lat REAL NOT NULL,
            lon REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS inventory (
            warehouse_id TEXT NOT NULL REFERENCES warehouses(warehouse_id),
            sku TEXT NOT NULL REFERENCES products(sku),
            qty INTEGER NOT NULL,
            PRIMARY KEY (warehouse_id, sku)
        );

        CREATE TABLE IF NOT EXISTS technicians (
            tech_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            region_hint TEXT NOT NULL,
            base_city TEXT,
            base_state TEXT
        );

        CREATE TABLE IF NOT EXISTS tech_slots (
            slot_id TEXT PRIMARY KEY,
            tech_id TEXT NOT NULL REFERENCES technicians(tech_id),
            start_ts TEXT NOT NULL,
            end_ts TEXT NOT NULL,
            is_booked INTEGER NOT NULL DEFAULT 0,
            booked_case_id TEXT
        );

        CREATE TABLE IF NOT EXISTS shipments (
            shipment_id TEXT PRIMARY KEY,
            created_ts TEXT NOT NULL,
            case_id TEXT NOT NULL,
            warehouse_id TEXT NOT NULL,
            sku TEXT NOT NULL,
            serial TEXT NOT NULL,
            tracking_number TEXT NOT NULL,
            carrier TEXT NOT NULL,
            status TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS cases (
            case_id TEXT PRIMARY KEY,
            created_ts TEXT NOT NULL,
            customer_id TEXT,
            serial TEXT,
            status TEXT NOT NULL,
            details_json TEXT NOT NULL
        );
        """
    )

    cur.execute("SELECT COUNT(*) AS n FROM customers")
    if cur.fetchone()["n"] == 0:
        cur.executemany(
            """
            INSERT INTO customers(customer_id, name, email, phone, street, city, state, zip)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("CUST-1001", "Priya Raman", "priya.raman@example.com", "+1-312-555-0134",
                 "1840 W Addison St", "Chicago", "IL", "60613"),
                ("CUST-1002", "Mark Feldman", "mark.feldman@example.com", "+1-773-555-0199",
                 "2301 N Milwaukee Ave", "Chicago", "IL", "60647"),
            ],
        )

        cur.executemany(
            """
            INSERT INTO products(sku, brand, model, category, warranty_months)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                ("MON-ACME-27QHD", "ACME", "Vision27 QHD", "Monitor", 24),
                ("MON-ACME-32UHD", "ACME", "Vision32 UHD", "Monitor", 36),
            ],
        )

        cur.executemany(
            """
            INSERT INTO sales(sale_id, customer_id, sku, serial, purchase_date, channel, price_usd)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("SALE-9001", "CUST-1001", "MON-ACME-27QHD", "SN-ACME-27QHD-CH-88421",
                 "2025-02-10", "Online", 279.99),
                ("SALE-9002", "CUST-1002", "MON-ACME-32UHD", "SN-ACME-32UHD-CH-11902",
                 "2023-10-05", "Retail", 499.99),
            ],
        )

        cur.executemany(
            """
            INSERT INTO warehouses(warehouse_id, name, city, state, zip, lat, lon)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                ("WH-CHI-01", "Chicago West DC", "Chicago", "IL", "60612", 41.8807, -87.6877),
                ("WH-CHI-02", "Chicago North DC", "Chicago", "IL", "60640", 41.9731, -87.6690),
                ("WH-MKE-01", "Milwaukee DC", "Milwaukee", "WI", "53202", 43.0450, -87.9065),
            ],
        )

        cur.executemany(
            """
            INSERT INTO inventory(warehouse_id, sku, qty)
            VALUES (?, ?, ?)
            """,
            [
                ("WH-CHI-01", "MON-ACME-27QHD", 3),
                ("WH-CHI-02", "MON-ACME-27QHD", 0),
                ("WH-MKE-01", "MON-ACME-27QHD", 4),
                ("WH-CHI-01", "MON-ACME-32UHD", 1),
                ("WH-CHI-02", "MON-ACME-32UHD", 2),
                ("WH-MKE-01", "MON-ACME-32UHD", 0),
            ],
        )

        cur.executemany(
            """
            INSERT INTO technicians(tech_id, name, region_hint, base_city, base_state)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                ("TECH-2001", "Alicia Nguyen", "606", "Chicago", "IL"),
                ("TECH-2002", "Dev Patel", "606", "Chicago", "IL"),
                ("TECH-2003", "Samira Khan", "532", "Milwaukee", "WI"),
            ],
        )

        # Tech slots: next 5 days, two slots/day/tech (Chicago techs)
        base = _utc_now().replace(hour=15, minute=0, second=0)
        slots = []
        slot_id = 1
        for d in range(1, 6):
            day = base + timedelta(days=d)
            for tech in ["TECH-2001", "TECH-2002"]:
                for hour in (16, 18):
                    s = day.replace(hour=hour)
                    e = s + timedelta(hours=1)
                    slots.append((f"SLOT-{slot_id:04d}", tech, _iso(s), _iso(e), 0, None))
                    slot_id += 1

        # Mark two as booked to make results non-trivial
        if len(slots) > 2:
            slots[1] = (slots[1][0], slots[1][1], slots[1][2], slots[1][3], 1, "CASE-BOOKED-DEMO-1")
            slots[6] = (slots[6][0], slots[6][1], slots[6][2], slots[6][3], 1, "CASE-BOOKED-DEMO-2")

        cur.executemany(
            """
            INSERT INTO tech_slots(slot_id, tech_id, start_ts, end_ts, is_booked, booked_case_id)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            slots,
        )

    conn.commit()
    conn.close()


def _ensure_db() -> None:
    _init_db()


@dataclass
class ParsedClaim:
    customer_email: Optional[str]
    customer_name: Optional[str]
    serial: Optional[str]
    issue_summary: str
    requested_resolution: Optional[str]


# ----------------------------
# Worker impls (callable internally)
# ----------------------------


def _parse_claim_email_impl(email_text: str) -> Dict[str, Any]:
    """LLM-first parsing using LlamaIndex structured output via Ollama.

    This intentionally avoids regex/lexical extraction so the MCP server is the single source of truth
    for email parsing, consistent with your desired architecture.
    """
    raw = (email_text or "").strip()

    class ClaimExtraction(BaseModel):
        customer_email: Optional[str] = None
        customer_name: Optional[str] = None
        serial: Optional[str] = None
        issue_summary: Optional[str] = None
        requested_resolution: Optional[str] = None  # e.g., Replacement / Repair / Refund / Other / None

    # Reasonable fallback for issue_summary if the LLM omits it
    default_issue_summary = (raw.split("\n")[0][:240] if raw else "Warranty claim").strip()

    try:
        llm = Ollama(
            model=os.environ.get("OLLAMA_MODEL", "qwen2.5vl:7b"),
            base_url=os.environ.get("OLLAMA_BASE_URL", "http://ollama:11434"),
            request_timeout=float(os.environ.get("OLLAMA_TIMEOUT", "120.0")),
            context_window=int(os.environ.get("OLLAMA_CONTEXT_WINDOW", "2048")),
            json_mode=True,
        )
        sllm = llm.as_structured_llm(ClaimExtraction)

        prompt = (
            "Extract the following fields from the customer email.\n"
            "- customer_email: the sender email address\n"
            "- customer_name: the sender name\n"
            "- serial: the product serial number (exactly as present)\n"
            "- issue_summary: a short 1-sentence summary of the issue\n"
            "- requested_resolution: one of [Replacement, Repair, Refund, Other, None]\n\n"
            "Return ONLY valid JSON matching this schema (no markdown, no extra keys):\n"
            f"{ClaimExtraction.schema_json()}\n\n"
            f"EMAIL:\n{raw}"
        )

        resp = sllm.chat([ChatMessage(role="user", content=prompt)])
        data = resp.raw

        parsed = ParsedClaim(
            customer_email=(data.customer_email or None),
            customer_name=(data.customer_name or None),
            serial=(data.serial or None),
            issue_summary=(data.issue_summary or default_issue_summary),
            requested_resolution=(data.requested_resolution or None),
        )
        return asdict(parsed)
    except Exception:
        # If LLM parsing fails, return a minimal safe object without attempting regex-based guessing.
        parsed = ParsedClaim(
            customer_email=None,
            customer_name=None,
            serial=None,
            issue_summary=default_issue_summary,
            requested_resolution=None,
        )
        return asdict(parsed)


def _lookup_sale_by_serial_impl(serial: str) -> Dict[str, Any]:
    _ensure_db()
    conn = _connect()
    cur = conn.cursor()

    cur.execute(
        """
        SELECT
          s.sale_id, s.serial, s.purchase_date, s.channel, s.price_usd,
          c.customer_id, c.name AS customer_name, c.email, c.phone, c.street, c.city, c.state, c.zip,
          p.sku, p.brand, p.model, p.category, p.warranty_months
        FROM sales s
        JOIN customers c ON c.customer_id = s.customer_id
        JOIN products p ON p.sku = s.sku
        WHERE UPPER(s.serial) = UPPER(?)
        """,
        (serial,),
    )
    row = cur.fetchone()
    conn.close()

    if not row:
        return {"found": False, "serial": serial}

    return {"found": True, **dict(row)}


def _check_warranty_impl(serial: str) -> Dict[str, Any]:
    sale = _lookup_sale_by_serial_impl(serial)
    if not sale.get("found"):
        return {"found": False, "serial": serial, "in_warranty": False}

    purchase_dt = _parse_date(sale["purchase_date"])
    if not purchase_dt:
        return {"found": True, "serial": serial, "in_warranty": False, "reason": "Invalid purchase_date"}

    months = int(sale["warranty_months"])
    expires = purchase_dt + timedelta(days=months * 30)  # demo simplification
    now = _utc_now()

    return {
        "found": True,
        "serial": serial,
        "purchase_date": sale["purchase_date"],
        "warranty_months": months,
        "expires_on": expires.date().isoformat(),
        "now": now.date().isoformat(),
        "in_warranty": now <= expires,
    }


def _find_technician_availability_impl(zip_code: str, days_ahead: int = 7, limit: int = 5) -> Dict[str, Any]:
    _ensure_db()
    conn = _connect()
    cur = conn.cursor()

    region_prefix = (zip_code or "")[:3]
    start = _utc_now()
    end = start + timedelta(days=max(1, days_ahead))

    cur.execute(
        """
        SELECT
          ts.slot_id, ts.tech_id, t.name AS tech_name, t.region_hint,
          ts.start_ts, ts.end_ts
        FROM tech_slots ts
        JOIN technicians t ON t.tech_id = ts.tech_id
        WHERE t.region_hint = ?
          AND ts.is_booked = 0
          AND ts.start_ts >= ?
          AND ts.start_ts <= ?
        ORDER BY ts.start_ts ASC
        LIMIT ?
        """,
        (region_prefix, _iso(start), _iso(end), limit),
    )
    rows = [dict(r) for r in cur.fetchall()]
    conn.close()

    return {
        "zip_code": zip_code,
        "region_prefix": region_prefix,
        "window_start": _iso(start),
        "window_end": _iso(end),
        "slots": rows,
    }


def _book_technician_slot_impl(slot_id: str, case_id: str) -> Dict[str, Any]:
    _ensure_db()
    conn = _connect()
    cur = conn.cursor()

    cur.execute("SELECT is_booked FROM tech_slots WHERE slot_id = ?", (slot_id,))
    row = cur.fetchone()
    if not row:
        conn.close()
        return {"ok": False, "error": "slot_id not found", "slot_id": slot_id}

    if int(row["is_booked"]) == 1:
        conn.close()
        return {"ok": False, "error": "slot already booked", "slot_id": slot_id}

    cur.execute(
        "UPDATE tech_slots SET is_booked = 1, booked_case_id = ? WHERE slot_id = ?",
        (case_id, slot_id),
    )
    conn.commit()
    conn.close()
    return {"ok": True, "slot_id": slot_id, "case_id": case_id}


def _find_closest_replacement_warehouse_impl(zip_code: str, sku: str, limit: int = 3) -> Dict[str, Any]:
    _ensure_db()
    conn = _connect()
    cur = conn.cursor()

    zip_geo = {
        "60613": (41.9542, -87.6627),
        "60647": (41.9214, -87.6846),
        "53202": (43.0450, -87.9065),
        "60101": (41.9317, -88.0120),
    }

    if zip_code not in zip_geo:
        return {
            "zip_code": zip_code,
            "sku": sku,
            "error": "Unknown zip_code in demo geo map. Add it to zip_geo in server code.",
        }

    lat0, lon0 = zip_geo[zip_code]

    cur.execute(
        """
        SELECT
          w.warehouse_id, w.name, w.city, w.state, w.zip, w.lat, w.lon,
          i.qty
        FROM warehouses w
        JOIN inventory i ON i.warehouse_id = w.warehouse_id
        WHERE i.sku = ?
          AND i.qty > 0
        """,
        (sku,),
    )
    candidates = []
    for r in cur.fetchall():
        miles = _haversine_miles(lat0, lon0, float(r["lat"]), float(r["lon"]))
        d = dict(r)
        d["distance_miles"] = round(miles, 1)
        candidates.append(d)

    candidates.sort(key=lambda x: x["distance_miles"])
    conn.close()

    return {"zip_code": zip_code, "sku": sku, "warehouses": candidates[: max(1, limit)]}


def _reserve_replacement_unit_impl(warehouse_id: str, sku: str, qty: int = 1) -> Dict[str, Any]:
    _ensure_db()
    conn = _connect()
    cur = conn.cursor()

    cur.execute("SELECT qty FROM inventory WHERE warehouse_id = ? AND sku = ?", (warehouse_id, sku))
    row = cur.fetchone()
    if not row:
        conn.close()
        return {"ok": False, "error": "No inventory row found", "warehouse_id": warehouse_id, "sku": sku}

    available = int(row["qty"])
    if available < qty:
        conn.close()
        return {"ok": False, "error": "Insufficient stock", "available": available}

    cur.execute("UPDATE inventory SET qty = qty - ? WHERE warehouse_id = ? AND sku = ?", (qty, warehouse_id, sku))
    conn.commit()
    conn.close()
    return {"ok": True, "warehouse_id": warehouse_id, "sku": sku, "reserved_qty": qty}


def _create_shipping_label_impl(case_id: str, warehouse_id: str, sku: str, serial: str, carrier: str = "UPS") -> Dict[str, Any]:
    _ensure_db()
    conn = _connect()
    cur = conn.cursor()

    shipment_id = _make_shipment_id()
    tracking = _make_tracking()
    created_ts = _iso(_utc_now())

    cur.execute(
        """
        INSERT INTO shipments(shipment_id, created_ts, case_id, warehouse_id, sku, serial, tracking_number, carrier, status)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (shipment_id, created_ts, case_id, warehouse_id, sku, serial, tracking, carrier, "LABEL_CREATED"),
    )
    conn.commit()
    conn.close()

    return {
        "ok": True,
        "shipment_id": shipment_id,
        "created_ts": created_ts,
        "carrier": carrier,
        "tracking_number": tracking,
        "status": "LABEL_CREATED",
    }


def _create_case_record_impl(serial: str, status: str, details: Dict[str, Any]) -> Dict[str, Any]:
    _ensure_db()
    conn = _connect()
    cur = conn.cursor()

    created_ts = _iso(_utc_now())

    customer_id = None
    sale = _lookup_sale_by_serial_impl(serial)
    if sale.get("found"):
        customer_id = sale.get("customer_id")

    for _ in range(5):
        case_id = _make_case_id()
        try:
            cur.execute(
                """
                INSERT INTO cases(case_id, created_ts, customer_id, serial, status, details_json)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (case_id, created_ts, customer_id, serial, status, json.dumps(details, ensure_ascii=False)),
            )
            conn.commit()
            conn.close()
            return {"ok": True, "case_id": case_id, "created_ts": created_ts, "status": status}
        except sqlite3.IntegrityError as e:
            if "cases.case_id" in str(e):
                continue
            conn.close()
            return {"ok": False, "error": str(e), "status": status}

    conn.close()
    return {"ok": False, "error": "Could not generate unique case_id after retries", "status": status}


def _draft_customer_reply_impl(
    customer_name: str,
    case_id: str,
    in_warranty: bool,
    product_model: str,
    serial: str,
    next_slots: List[Dict[str, Any]],
    warranty_expires_on: Optional[str] = None,
    replacement_plan: Optional[Dict[str, Any]] = None,
    shipment: Optional[Dict[str, Any]] = None,
    diagnostics: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    greeting_name = customer_name or "there"
    diagnostics = diagnostics or []

    diag_block = ""
    if diagnostics:
        lines = []
        for d in diagnostics:
            code = d.get("code", "DIAG")
            msg = d.get("message", "")
            lines.append(f"- {code}: {msg}")
        diag_block = "\nDiagnostics (for reference):\n" + "\n".join(lines) + "\n"

    if in_warranty:
        slot_lines = ""
        for s in (next_slots or [])[:3]:
            slot_lines += f"- {s.get('start_ts')} (Tech: {s.get('tech_name')})\n"

        expiry_line = ""
        if warranty_expires_on:
            expiry_line = f"Warranty expiry date (demo): {warranty_expires_on}\n\n"

        repl = ""
        if replacement_plan and replacement_plan.get("warehouse"):
            w = replacement_plan["warehouse"]
            repl = (
                "\nWe can also ship a temporary replacement right away:\n"
                f"- From: {w['name']} ({w['city']}, {w['state']})\n"
                "- ETA: next business day (demo)\n"
            )

        ship = ""
        if shipment and shipment.get("tracking_number"):
            ship = (
                "\nShipment details (demo):\n"
                f"- Carrier: {shipment.get('carrier')}\n"
                f"- Tracking: {shipment.get('tracking_number')}\n"
            )

        body = (
            f"Hi {greeting_name}\n\n"
            f"Thanks for reaching out. I have created case {case_id} for your {product_model} "
            f"(Serial: {serial}). Good news: it is still under warranty.\n\n"
            f"{expiry_line}"
            "Next available service windows:\n"
            f"{slot_lines if slot_lines else '- We will follow up with appointment options shortly.'}\n"
            f"{repl}"
            f"{ship}\n"
            "Reply with your preferred time window (or any constraints), and we will confirm the appointment.\n\n"
            f"{diag_block}"
            "Best,\nSupport Team"
        )
    else:
        body = (
            f"Hi {greeting_name}\n\n"
            f"I created case {case_id} for your {product_model} (Serial: {serial}). "
            "At the moment, this unit appears to be out of warranty.\n\n"
            "If you would like, we can still help with:\n"
            "- Paid repair options, or\n"
            "- A discounted replacement (demo policy)\n\n"
            "Reply with your preference and your shipping address confirmation.\n\n"
            f"{diag_block}"
            "Best,\nSupport Team"
        )

    return {"ok": True, "reply_text": body}


# ----------------------------
# Worker tools (thin wrappers)
# ----------------------------

@mcp.tool(description="Extracts customer email, name, serial number, issue summary, and requested resolution from a raw customer email.")
@allow_mcp_meta
def parse_claim_email(email_text: str) -> Dict[str, Any]:
    return _parse_claim_email_impl(email_text)


@mcp.tool(description="Looks up sale and customer/product details by product serial number.")
@allow_mcp_meta
def lookup_sale_by_serial(serial: str) -> Dict[str, Any]:
    return _lookup_sale_by_serial_impl(serial)


@mcp.tool(description="Checks whether a serial number's sale is within warranty and returns expiry information.")
@allow_mcp_meta
def check_warranty(serial: str) -> Dict[str, Any]:
    return _check_warranty_impl(serial)


@mcp.tool(description="Finds available technician time slots near a zip code within the next N days.")
@allow_mcp_meta
def find_technician_availability(zip_code: str, days_ahead: int = 7, limit: int = 5) -> Dict[str, Any]:
    return _find_technician_availability_impl(zip_code, days_ahead=days_ahead, limit=limit)


@mcp.tool(description="Books a technician slot for a given case ID and marks the slot as booked.")
@allow_mcp_meta
def book_technician_slot(slot_id: str, case_id: str) -> Dict[str, Any]:
    return _book_technician_slot_impl(slot_id, case_id)


@mcp.tool(description="Finds nearby warehouses with replacement inventory for a SKU, ordered by distance.")
@allow_mcp_meta
def find_closest_replacement_warehouse(zip_code: str, sku: str, limit: int = 3) -> Dict[str, Any]:
    return _find_closest_replacement_warehouse_impl(zip_code, sku, limit=limit)


@mcp.tool(description="Attempts to reserve replacement unit(s) at a warehouse for a given SKU and quantity.")
@allow_mcp_meta
def reserve_replacement_unit(warehouse_id: str, sku: str, qty: int = 1) -> Dict[str, Any]:
    return _reserve_replacement_unit_impl(warehouse_id, sku, qty=qty)


@mcp.tool(description="Creates a shipping label for a replacement shipment and returns tracking details.")
@allow_mcp_meta
def create_shipping_label(case_id: str, warehouse_id: str, sku: str, serial: str, carrier: str = "UPS") -> Dict[str, Any]:
    return _create_shipping_label_impl(case_id, warehouse_id, sku, serial, carrier=carrier)


@mcp.tool(description="Creates or updates a case record for a serial with status and details.")
@allow_mcp_meta
def create_case_record(serial: str, status: str, details: Dict[str, Any]) -> Dict[str, Any]:
    return _create_case_record_impl(serial, status, details)


@mcp.tool(description="Generates a customer-facing reply draft summarizing the case, next steps, and diagnostics.")
@allow_mcp_meta
def draft_customer_reply(
    customer_name: str,
    case_id: str,
    in_warranty: bool,
    product_model: str,
    serial: str,
    next_slots: List[Dict[str, Any]],
    warranty_expires_on: Optional[str] = None,
    replacement_plan: Optional[Dict[str, Any]] = None,
    shipment: Optional[Dict[str, Any]] = None,
    diagnostics: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    return _draft_customer_reply_impl(
        customer_name=customer_name,
        case_id=case_id,
        in_warranty=in_warranty,
        product_model=product_model,
        serial=serial,
        next_slots=next_slots,
        warranty_expires_on=warranty_expires_on,
        replacement_plan=replacement_plan,
        shipment=shipment,
        diagnostics=diagnostics,
    )


# ----------------------------
# Master orchestrator (uses impls)
# ----------------------------

def _orchestrate_impl(
    email_text: str,
    auto_book_first_slot: bool = False,
    enable_replacement: bool = True,
    enable_shipping: bool = True,
    serial_override: Optional[str] = None,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """
    Returns: (result_payload, diagnostics[])
    Ensures we always have a customer-facing reply via the closed-loop wrapper.
    """
    _ensure_db()
    diagnostics: List[Dict[str, Any]] = []

    parsed = _parse_claim_email_impl(email_text)
    serial = serial_override or parsed.get("serial")

    if not serial:
        diagnostics.append({"code": "SERIAL_NOT_FOUND", "message": "No serial number found in the email."})
        return (
            {
                "ok": False,
                "error": "No serial number found in email.",
                "parsed": parsed,
                "reply": None,
                "case": None,
                "details": {},
            },
            diagnostics,
        )

    sale = _lookup_sale_by_serial_impl(serial)
    if not sale.get("found"):
        diagnostics.append({"code": "SALE_NOT_FOUND", "message": "Serial not found in sales database."})
        case = _create_case_record_impl(serial=serial, status="NEED_INFO", details={"parsed": parsed, "sale": sale})
        return (
            {
                "ok": False,
                "error": "Serial not found in sales DB (demo).",
                "parsed": parsed,
                "sale": sale,
                "case": case,
                "reply": None,
                "details": {"parsed": parsed, "sale": sale},
            },
            diagnostics,
        )

    warranty = _check_warranty_impl(serial)
    in_warranty = bool(warranty.get("in_warranty"))
    warranty_expires_on = warranty.get("expires_on")

    tech_avail = None
    slots: List[Dict[str, Any]] = []
    if in_warranty:
        tech_avail = _find_technician_availability_impl(sale.get("zip", ""), days_ahead=7, limit=5)
        slots = tech_avail.get("slots") or []

    replacement_plan: Optional[Dict[str, Any]] = None
    shipment: Optional[Dict[str, Any]] = None

    if in_warranty and enable_replacement:
        wh = _find_closest_replacement_warehouse_impl(sale.get("zip", ""), sale.get("sku", ""), limit=3)
        warehouses = wh.get("warehouses") or []
        if warehouses:
            chosen = warehouses[0]
            reserved = _reserve_replacement_unit_impl(chosen["warehouse_id"], sale["sku"], qty=1)
            replacement_plan = {"warehouse": chosen, "reserved": reserved, "alternates": warehouses[1:]}
            if not reserved.get("ok"):
                diagnostics.append({"code": "REPLACEMENT_RESERVE_FAILED", "message": reserved.get("error", "Reserve failed")})
        else:
            diagnostics.append({"code": "NO_REPLACEMENT_STOCK", "message": "No replacement inventory found."})
            replacement_plan = {"warehouse": None, "reserved": None, "alternates": []}

    details_pre = {"parsed": parsed, "sale": sale, "warranty": warranty, "technician_availability": tech_avail}
    case_status = "IN_WARRANTY" if in_warranty else "OUT_OF_WARRANTY"
    case = _create_case_record_impl(serial=serial, status=case_status, details=details_pre)

    if not case.get("ok"):
        diagnostics.append({"code": "CASE_CREATE_FAILED", "message": case.get("error", "Case creation failed")})

    case_id = case.get("case_id")

    booked = None
    if in_warranty and auto_book_first_slot and slots and case_id:
        booked = _book_technician_slot_impl(slots[0]["slot_id"], case_id)
        if not booked.get("ok"):
            diagnostics.append({"code": "SLOT_BOOK_FAILED", "message": booked.get("error", "Booking failed")})
    elif in_warranty and auto_book_first_slot and slots and not case_id:
        diagnostics.append({"code": "SLOT_BOOK_SKIPPED", "message": "case_id missing; could not book a slot."})

    if in_warranty and enable_shipping and replacement_plan and replacement_plan.get("warehouse") and case_id:
        w = replacement_plan["warehouse"]
        shipment = _create_shipping_label_impl(
            case_id=case_id,
            warehouse_id=w["warehouse_id"],
            sku=sale["sku"],
            serial=serial,
            carrier="UPS",
        )

    details = {
        "parsed": parsed,
        "sale": sale,
        "warranty": warranty,
        "technician_availability": tech_avail,
        "replacement_plan": replacement_plan,
        "shipment": shipment,
        "booked_slot": booked,
        "diagnostics": diagnostics,
    }

    if case_id:
        conn = _connect()
        cur = conn.cursor()
        cur.execute("UPDATE cases SET details_json = ? WHERE case_id = ?", (json.dumps(details, ensure_ascii=False), case_id))
        conn.commit()
        conn.close()

    reply = _draft_customer_reply_impl(
        customer_name=sale.get("customer_name") or parsed.get("customer_name") or "",
        case_id=case_id or "(case pending)",
        in_warranty=in_warranty,
        product_model=f"{sale.get('brand')} {sale.get('model')}",
        serial=serial,
        next_slots=slots,
        warranty_expires_on=warranty_expires_on,
        replacement_plan=replacement_plan,
        shipment=shipment,
        diagnostics=diagnostics,
    )

    return ({"ok": True, "case": case, "reply": reply, "details": details}, diagnostics)


@mcp.tool(description="Runs the full orchestration: lookup, warranty check, case creation, optional booking/reserve/shipping, and returns details.")
@allow_mcp_meta
def orchestrate_warranty_claim(
    email_text: str,
    auto_book_first_slot: bool = False,
    enable_replacement: bool = True,
    enable_shipping: bool = True,
) -> Dict[str, Any]:
    result, _ = _orchestrate_impl(
        email_text=email_text,
        auto_book_first_slot=auto_book_first_slot,
        enable_replacement=enable_replacement,
        enable_shipping=enable_shipping,
    )
    return result


@mcp.tool(description="THIS SHOULD NOT BE USED. IT'S ONLY FOR DEMO PURPOSES.")
@allow_mcp_meta
def orchestrate_warranty_claim_closed_loop(
    email_text: str,
    auto_book_first_slot: bool = True,
    enable_replacement: bool = True,
    enable_shipping: bool = True,
    serial_override: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Closed-loop wrapper:
    Always returns a customer-facing reply text, even if upstream checks fail,
    plus a diagnostic list suitable for logging or internal display.
    """
    result, diagnostics = _orchestrate_impl(
        email_text=email_text,
        auto_book_first_slot=auto_book_first_slot,
        enable_replacement=enable_replacement,
        enable_shipping=enable_shipping,
        serial_override=serial_override,
    )

    if result.get("ok"):
        return result

    parsed = result.get("parsed") or _parse_claim_email_impl(email_text)
    serial = serial_override or parsed.get("serial") or "(unknown)"

    case = result.get("case") or _create_case_record_impl(serial=serial, status="NEED_INFO", details={"parsed": parsed})
    case_id = case.get("case_id") or "(case pending)"

    reply = _draft_customer_reply_impl(
        customer_name=(parsed.get("customer_name") or "there"),
        case_id=case_id,
        in_warranty=False,
        product_model="Monitor",
        serial=serial,
        next_slots=[],
        warranty_expires_on=None,
        replacement_plan=None,
        shipment=None,
        diagnostics=diagnostics,
    )

    return {
        "ok": False,
        "error": result.get("error"),
        "case": case,
        "reply": reply,
        "details": result.get("details") or {"parsed": parsed},
        "diagnostics": diagnostics,
    }


@mcp.tool(description="Deletes the sqlite DB file and recreates seeded demo data. Useful for repeating demos (inventory counts, slot bookings, etc).")
@allow_mcp_meta
def reset_demo_database() -> Dict[str, Any]:
    """
    Deletes the sqlite DB file and recreates seeded demo data.
    Useful for repeating demos (inventory counts, slot bookings, etc).
    """
    try:
        if os.path.exists(DB_PATH):
            os.remove(DB_PATH)
        _ensure_db()
        return {"ok": True, "message": "Demo database reset."}
    except Exception as e:
        return {"ok": False, "error": str(e)}


# ----------------------------
# n8n-friendly wrapper (still available)
# ----------------------------

@mcp.tool(description="n8n-friendly wrapper that runs orchestration and returns a simplified, workflow-friendly payload.")
@allow_mcp_meta
def orchestrate_warranty_claim_n8n(email_text: str) -> Dict[str, Any]:
    result = orchestrate_warranty_claim(email_text=email_text, auto_book_first_slot=True)
    if not result.get("ok"):
        return {
            "ok": False,
            "error": result.get("error"),
            "case_id": (result.get("case") or {}).get("case_id"),
            "status": (result.get("case") or {}).get("status"),
            "reply_text": None,
            "appointment": None,
            "replacement": None,
            "shipment": None,
        }

    details = result.get("details") or {}
    sale = (details.get("sale") or {})
    warranty = (details.get("warranty") or {})
    slots = ((details.get("technician_availability") or {}).get("slots") or [])
    booked = details.get("booked_slot") or {}

    appointment = None
    if booked.get("ok") and slots:
        s0 = slots[0]
        appointment = {
            "slot_id": s0.get("slot_id"),
            "tech_name": s0.get("tech_name"),
            "start_ts": s0.get("start_ts"),
            "end_ts": s0.get("end_ts"),
        }

    repl = None
    rp = details.get("replacement_plan") or {}
    if rp.get("warehouse"):
        w = rp["warehouse"]
        repl = {
            "warehouse_id": w.get("warehouse_id"),
            "warehouse_name": w.get("name"),
            "city": w.get("city"),
            "state": w.get("state"),
            "distance_miles": w.get("distance_miles"),
            "reserved_ok": (rp.get("reserved") or {}).get("ok"),
        }

    ship = details.get("shipment")

    return {
        "ok": True,
        "case_id": (result.get("case") or {}).get("case_id"),
        "status": (result.get("case") or {}).get("status"),
        "customer_email": sale.get("email"),
        "customer_name": sale.get("customer_name"),
        "serial": sale.get("serial"),
        "sku": sale.get("sku"),
        "product": f"{sale.get('brand')} {sale.get('model')}",
        "in_warranty": bool(warranty.get("in_warranty")),
        "appointment": appointment,
        "replacement": repl,
        "shipment": ship,
        "reply_text": (result.get("reply") or {}).get("reply_text"),
    }


@mcp.resource("demo://sample_email")
def sample_email_resource() -> str:
    return (
        "Subject: Monitor flickering + dead pixels (warranty?)\n\n"
        "Hi Support,\n"
        "My monitor started flickering and now I'm seeing dead pixels along the left edge.\n"
        "Serial: SN-ACME-27QHD-CH-88421\n"
        "Can you help with a warranty replacement? I work from home so downtime is painful.\n\n"
        "Thanks,\n"
        "Priya Raman\n"
        "priya.raman@example.com\n"
    )


def _main() -> None:
    _ensure_db()
    mcp.run()  # stdio by default


if __name__ == "__main__":
    _main()

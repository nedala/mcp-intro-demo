import asyncio
import json
from typing import Dict, Any, List

import streamlit as st

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport


DEFAULT_EMAIL = """Subject: Monitor flickering + dead pixels (warranty?)

Hi Support,
My monitor started flickering and now I'm seeing dead pixels along the left edge.
Serial: SN-ACME-27QHD-CH-88421
Can you help with a warranty replacement? I work from home so downtime is painful.

Thanks,
Priya Raman
priya.raman@example.com
"""


# ----------------------------
# MCP result normalization
# ----------------------------
def tool_dict(r):
    """
    Convert FastMCP CallToolResult -> plain dict so .get() works.
    Prefers structured_content/data (already parsed JSON).
    """
    if hasattr(r, "structured_content") and r.structured_content is not None:
        return r.structured_content
    if hasattr(r, "data") and r.data is not None:
        return r.data
    if hasattr(r, "content") and r.content:
        first = r.content[0]
        if hasattr(first, "text"):
            try:
                return json.loads(first.text)
            except Exception:
                return {"raw_text": first.text}
    return {"raw": str(r)}


# ----------------------------
# Verbose orchestration (tool-by-tool), with an optional closed-loop finalization
# ----------------------------
async def run_verbose(
    email_text: str,
    auto_book: bool,
    do_replacement: bool,
    do_shipping: bool,
    also_run_closed_loop: bool,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "ok": False,
        "failed_at": None,
        "steps": [],
        "stages": {},
        "final_closed_loop": None,
    }

    progress = st.progress(0)
    stage_box = st.empty()
    live_box = st.empty()

    def update(pct: int, label: str, failed: bool = False):
        if failed:
            stage_box.error(label)
        else:
            stage_box.info(label)
        progress.progress(pct)
        live_box.json(out)

    def add_step(name: str, args: Dict[str, Any], result: Any):
        out["steps"].append({"step": name, "args": args, "result": result})

    transport = StreamableHttpTransport(url="http://mcp:8000/mcp")
    client = Client(transport)

    try:

        update(12, "Connecting to MCP (Streamable HTTP)")
        async with client:
            # 2) parse_claim_email
            update(18, "Step 1: MCP tool parse_claim_email")
            r = await client.call_tool("parse_claim_email", {"email_text": email_text})
            parsed = tool_dict(r)
            out["stages"]["parse_claim_email"] = parsed
            add_step("parse_claim_email", {"email_text": "[omitted]"}, parsed)
            use_serial = parsed.get("serial")
            if not use_serial:
                out["failed_at"] = "parse_claim_email"
                update(20, "No serial available from parse_claim_email. Skipping tool-by-tool remainder.", failed=True)

            # 3) lookup_sale_by_serial
            sale = {"found": False}
            if use_serial:
                update(28, "Step 2: MCP tool lookup_sale_by_serial")
                r = await client.call_tool("lookup_sale_by_serial", {"serial": use_serial})
                sale = tool_dict(r)
                out["stages"]["lookup_sale_by_serial"] = sale
                add_step("lookup_sale_by_serial", {"serial": use_serial}, sale)

            # If sale not found, create NEED_INFO case for visibility
            case = None
            if use_serial and not sale.get("found"):
                update(35, "Step 3: MCP tool create_case_record (NEED_INFO)")
                r = await client.call_tool(
                    "create_case_record",
                    {"serial": use_serial, "status": "NEED_INFO", "details": {"parsed": parsed}},
                )
                case = tool_dict(r)
                out["stages"]["create_case_record_need_info"] = case
                add_step("create_case_record", {"serial": use_serial, "status": "NEED_INFO"}, case)

                out["failed_at"] = "lookup_sale_by_serial"
                out["error"] = "Serial not found in sales DB (demo)."

            # 4) check_warranty
            warranty = None
            in_warranty = False
            if sale.get("found"):
                update(42, "Step 3: MCP tool check_warranty")
                r = await client.call_tool("check_warranty", {"serial": use_serial})
                warranty = tool_dict(r)
                out["stages"]["check_warranty"] = warranty
                add_step("check_warranty", {"serial": use_serial}, warranty)
                in_warranty = bool(warranty.get("in_warranty"))

            # 5) find_technician_availability
            tech_avail = None
            slots: List[Dict[str, Any]] = []
            if sale.get("found") and in_warranty:
                update(52, "Step 4: MCP tool find_technician_availability")
                r = await client.call_tool(
                    "find_technician_availability",
                    {"zip_code": sale.get("zip", ""), "days_ahead": 7, "limit": 5},
                )
                tech_avail = tool_dict(r)
                out["stages"]["find_technician_availability"] = tech_avail
                add_step("find_technician_availability", {"zip_code": sale.get("zip", "")}, tech_avail)
                slots = tech_avail.get("slots") or []
            elif sale.get("found"):
                out["stages"]["find_technician_availability"] = {"skipped": True, "reason": "Out of warranty"}
                add_step("find_technician_availability", {"skipped": True}, out["stages"]["find_technician_availability"])

            # 6) create_case_record (IN/OUT)
            case_id = None
            if sale.get("found"):
                update(60, "Step 5: MCP tool create_case_record (IN/OUT_OF_WARRANTY)")
                details_pre = {"parsed": parsed, "sale": sale, "warranty": warranty, "technician_availability": tech_avail}
                status = "IN_WARRANTY" if in_warranty else "OUT_OF_WARRANTY"
                r = await client.call_tool(
                    "create_case_record",
                    {"serial": use_serial, "status": status, "details": details_pre},
                )
                case = tool_dict(r)
                out["stages"]["create_case_record"] = case
                add_step("create_case_record", {"serial": use_serial, "status": status}, case)
                case_id = case.get("case_id")

            # 7) book_technician_slot
            booked = None
            if sale.get("found") and in_warranty and auto_book and slots and case_id:
                update(68, "Step 6: MCP tool book_technician_slot")
                r = await client.call_tool(
                    "book_technician_slot",
                    {"slot_id": slots[0]["slot_id"], "case_id": case_id},
                )
                booked = tool_dict(r)
                out["stages"]["book_technician_slot"] = booked
                add_step("book_technician_slot", {"slot_id": slots[0]["slot_id"], "case_id": case_id}, booked)

                # Refresh availability to reflect the booking
                update(70, "Refreshing technician availability after booking")
                r = await client.call_tool(
                    "find_technician_availability",
                    {"zip_code": sale.get("zip", ""), "days_ahead": 7, "limit": 5},
                )
                tech_after = tool_dict(r)
                out["stages"]["find_technician_availability_after_booking"] = tech_after
                add_step("find_technician_availability_after_booking", {"zip_code": sale.get("zip", "")}, tech_after)

            else:
                out["stages"]["book_technician_slot"] = {"skipped": True, "reason": "No slots / not in warranty / auto-book off / missing case_id"}
                add_step("book_technician_slot", {"skipped": True}, out["stages"]["book_technician_slot"])

            # 8) find_closest_replacement_warehouse + reserve
            replacement_plan = None
            if sale.get("found") and in_warranty and do_replacement:
                update(76, "Step 7: MCP tool find_closest_replacement_warehouse")
                r = await client.call_tool(
                    "find_closest_replacement_warehouse",
                    {"zip_code": sale.get("zip", ""), "sku": sale.get("sku", ""), "limit": 3},
                )
                wh = tool_dict(r)
                out["stages"]["find_closest_replacement_warehouse"] = wh
                add_step("find_closest_replacement_warehouse", {"zip_code": sale.get("zip", ""), "sku": sale.get("sku", "")}, wh)

                warehouses = wh.get("warehouses") or []
                if warehouses:
                    chosen = warehouses[0]
                    update(84, "Step 8: MCP tool reserve_replacement_unit")
                    r = await client.call_tool(
                        "reserve_replacement_unit",
                        {"warehouse_id": chosen["warehouse_id"], "sku": sale["sku"], "qty": 1},
                    )
                    reserved = tool_dict(r)
                    out["stages"]["reserve_replacement_unit"] = reserved
                    add_step("reserve_replacement_unit", {"warehouse_id": chosen["warehouse_id"], "sku": sale["sku"], "qty": 1}, reserved)
                    replacement_plan = {"warehouse": chosen, "reserved": reserved, "alternates": warehouses[1:]}
                else:
                    replacement_plan = {"warehouse": None, "reserved": None, "alternates": []}
            elif sale.get("found") and in_warranty:
                out["stages"]["find_closest_replacement_warehouse"] = {"skipped": True, "reason": "replacement disabled"}
                out["stages"]["reserve_replacement_unit"] = {"skipped": True, "reason": "replacement disabled"}
            else:
                out["stages"]["find_closest_replacement_warehouse"] = {"skipped": True, "reason": "out of warranty / sale missing"}
                out["stages"]["reserve_replacement_unit"] = {"skipped": True, "reason": "out of warranty / sale missing"}

            # 9/10) create_shipping_label
            shipment = None
            if sale.get("found") and in_warranty and do_shipping and replacement_plan and replacement_plan.get("warehouse") and case_id:
                update(92, "Step 9: MCP tool create_shipping_label")
                w = replacement_plan["warehouse"]
                r = await client.call_tool(
                    "create_shipping_label",
                    {"case_id": case_id, "warehouse_id": w["warehouse_id"], "sku": sale["sku"], "serial": use_serial, "carrier": "UPS"},
                )
                shipment = tool_dict(r)
                out["stages"]["create_shipping_label"] = shipment
                add_step("create_shipping_label", {"case_id": case_id, "warehouse_id": w["warehouse_id"], "sku": sale["sku"], "serial": use_serial}, shipment)
            else:
                out["stages"]["create_shipping_label"] = {"skipped": True, "reason": "shipping disabled / no replacement / missing case_id / not in warranty"}
                add_step("create_shipping_label", {"skipped": True}, out["stages"]["create_shipping_label"])

            # draft_customer_reply (tool-by-tool view)
            if sale.get("found") and case_id:
                update(96, "Draft reply (tool-by-tool): MCP tool draft_customer_reply")
                r = await client.call_tool(
                    "draft_customer_reply",
                    {
                        "customer_name": sale.get("customer_name") or parsed.get("customer_name") or "",
                        "case_id": case_id,
                        "in_warranty": in_warranty,
                        "product_model": f"{sale.get('brand')} {sale.get('model')}",
                        "serial": use_serial,
                        "next_slots": slots,
                        "warranty_expires_on": (warranty or {}).get("expires_on"),
                        "replacement_plan": replacement_plan,
                        "shipment": shipment,
                    },
                )
                reply = tool_dict(r)
                out["stages"]["draft_customer_reply_tool_by_tool"] = reply
                add_step("draft_customer_reply", {"case_id": case_id, "in_warranty": in_warranty}, reply)

        # Closed-loop finalization (recommended “real” behavior)
        if also_run_closed_loop:
            update(98, "Finalization: MCP tool orchestrate_warranty_claim_closed_loop")
            async with client:
                r = await client.call_tool(
                    "orchestrate_warranty_claim_closed_loop",
                    {
                        "email_text": email_text,
                        "auto_book_first_slot": auto_book,
                        "enable_replacement": do_replacement,
                        "enable_shipping": do_shipping,
                    },
                )
                final = tool_dict(r)

            out["final_closed_loop"] = final
            out["ok"] = bool(final.get("ok"))
        else:
            out["ok"] = out.get("failed_at") is None

        update(100, "Completed", failed=out.get("ok") is not True)
        return out

    except Exception as e:
        out["ok"] = False
        out["failed_at"] = out["failed_at"] or "runtime_exception"
        out["error"] = str(e)
        update(100, f"Failed at: {out['failed_at']} — {e}", failed=True)
        return out


# ----------------------------
# UI
# ----------------------------
st.set_page_config(page_title="Warranty Orchestration Demo", layout="wide")

st.title("Warranty Orchestration Demo")
st.caption(
    "This page shows each MCP tool call, inputs, and outputs. "
    "It can also run the closed-loop orchestration tool that always returns a draft customer reply."
)

q_col, a_col = st.columns(2)
with q_col:
    email_text = st.text_area("Customer email", value=DEFAULT_EMAIL, height=300)

with st.sidebar:
    st.subheader("Run options")
    auto_book = st.toggle(
        "Auto-book technician slot",
        value=True,
        key="auto_book",
        help="If the claim is in-warranty and a slot is available, the first slot is booked against the created case.",
    )
    do_replacement = st.toggle(
        "Reserve replacement inventory",
        value=True,
        key="do_replacement",
        help="If in-warranty, select the closest warehouse with stock and reserve one unit.",
    )
    do_shipping = st.toggle(
        "Create shipping label",
        value=True,
        key="do_shipping",
        help="If a replacement was reserved and a case exists, create a shipping label and tracking number.",
    )
    also_run_closed_loop = st.toggle(
        "Run closed-loop response",
        value=True,
        key="also_run_closed_loop",
        help="Calls the server's closed-loop tool that guarantees a draft reply plus diagnostics, even if earlier steps fail.",
    )
    st.markdown("---")
    with st.expander("MCP tool list", expanded=False):
        st.caption(
            """The demo MCP server implements the following tools:
1. **parse_claim_email**: Extracts customer email, customer name, serial number, issue summary, and requested resolution.
2. **lookup_sale_by_serial**: Looks up the sale record for a serial number and returns customer, product, and purchase info.
3. **check_warranty**: Uses the sale record to compute warranty expiry and whether the serial is still under warranty.
4. **find_technician_availability**: Returns the next available service slots for the customer's region (based on ZIP prefix).
5. **book_technician_slot**: Books a specific technician slot against a case id (a calendar hold in the demo database).
6. **find_closest_replacement_warehouse**: Finds warehouses that have inventory for the SKU and sorts by distance to ZIP.
7. **reserve_replacement_unit**: Decrements inventory for a warehouse/SKU to reserve stock for the replacement.
8. **create_case_record**: Creates a case record in the database and stores an initial details payload.
9. **create_shipping_label**: Creates a shipment record with a mock tracking number.
10. **draft_customer_reply**: Generates the customer-facing email based on warranty status, appointment options, and shipment.
11. **orchestrate_warranty_claim_closed_loop**: Runs end-to-end orchestration and always returns a reply plus diagnostics.
12. **reset_demo_database**: Resets the demo database to a seeded initial state (inventory and technician slots).
            """.strip()
        )

    with st.expander("Reset Database", expanded=False):
        if st.button("Reset Demo Database", type="secondary"):
            transport = StreamableHttpTransport(url="http://mcp:8000/mcp")
            client = Client(transport)

            async def _reset_db():
                async with client:
                    r = await client.call_tool("reset_demo_database", {})
                    result = tool_dict(r)
                    if result.get("ok"):
                        st.success(result.get("message", "Database reset."))
                    else:
                        st.error(result.get("error", "Database reset failed."))

            asyncio.run(_reset_db())

    with st.expander("Service URLs", expanded=False):
        st.caption("- MCP (HTTP): `http://mcp:8000/mcp`")
        st.caption("- Ollama: `http://ollama:11434`")
        st.caption("- Streamlit: `http://streamlit:8501`")

if st.columns(5)[2].button("Run", type="primary"):
    st.session_state["last_out"] = asyncio.run(
        run_verbose(
            email_text=email_text,
            auto_book=auto_book,
            do_replacement=do_replacement,
            do_shipping=do_shipping,
            also_run_closed_loop=also_run_closed_loop,
        )
    )

out = st.session_state.get("last_out")
if out:
    st.subheader("Step-by-step tool calls")
    for i, step in enumerate(out.get("steps") or [], start=1):
        with st.expander(f"{i:02d}. {step['step']}"):
            st.write("Args")
            st.json(step.get("args"))
            st.write("Result")
            st.json(step.get("result"))

    final = out.get("final_closed_loop") or {}
    if final:
        reply_text = ((final.get("reply") or {}).get("reply_text"))
        if reply_text:
            with a_col:
                st.text_area("Reply email", value=reply_text, height=300)

        diagnostics = final.get("diagnostics") or (final.get("details") or {}).get("diagnostics") or []
        if diagnostics:
            st.subheader("Diagnostics")
            st.json(diagnostics)

"""Sync between ERPNext and a self-hosted Beatplan field sales app (Supabase).

* Customers marked 'Beatplan dealer'  -> Beatplan dealer directory (eld_dealers)
* Items marked 'Sell in Beatplan'     -> Beatplan products (+ visibility per area)
* Approved Beatplan orders            -> Sales Orders (draft or submitted)
* Validated Beatplan collections      -> Payment Entries (draft or submitted)
* Submitted Sales Invoice numbers     -> written back on the Beatplan order
"""
import re
import uuid
from collections import OrderedDict

import frappe
from frappe.utils import add_days, get_datetime, getdate, now_datetime, nowdate

from beatplan_erpnext.client import BeatplanClient, BeatplanError

DEFAULT_STATUSES = "PENDING,DISPATCHED,RECEIVED,PAID"
STEP_LABEL = {
	"push_customers": "Customers",
	"push_items": "Items",
	"pull_orders": "Orders",
	"pull_payments": "Collections",
	"push_invoices": "Invoices",
}


def norm_name(value):
	"""Same rule Beatplan uses for eld_dealers.name_normalized."""
	return re.sub(r"\s+", " ", (value or "").strip()).lower()


def norm_area(value):
	"""Same rule Beatplan uses to match area names (case and spaces ignored)."""
	return (value or "").strip().replace(" ", "").lower()


def settings():
	return frappe.get_single("Beatplan Settings")


def get_client(s=None):
	s = s or settings()
	return BeatplanClient(s.supabase_url, s.get_password("service_key", raise_exception=False))


def log(step, title, created=0, updated=0, skipped=0, notes=None, error=None):
	state = "Error" if error else ("Warning" if notes else "OK")
	message = "\n".join(([error] if error else []) + (notes or []))
	doc = frappe.get_doc({
		"doctype": "Beatplan Sync Log", "step": step, "state": state, "title": title,
		"created_count": created, "updated_count": updated, "skipped_count": skipped,
		"message": message or None,
	})
	doc.insert(ignore_permissions=True)
	return doc


def since(s):
	return add_days(now_datetime(), -int(s.lookback_days or 60)).strftime("%Y-%m-%dT%H:%M:%S")


# ---------------------------------------------------------------- entry points
def scheduled_sync():
	s = settings()
	if not s.enabled:
		return
	run_all(s=s)


def run_all(client=None, s=None):
	s = s or settings()
	try:
		client = client or get_client(s)
	except BeatplanError as exc:
		log("Connection", "Beatplan not configured", error=str(exc))
		return False
	steps = [
		("push_customers", push_customers),
		("push_items", push_items),
		("pull_orders", pull_orders),
		("pull_payments", pull_payments),
		("push_invoices", push_invoice_numbers),
	]
	for flag, fn in steps:
		if not s.get(flag):
			continue
		frappe.db.savepoint(flag)
		try:
			fn(client, s)
		except BeatplanError as exc:
			# Undo this step only; earlier steps stay.
			frappe.db.rollback(save_point=flag)
			log(STEP_LABEL[flag], "Stopped: Beatplan error", error=str(exc))
	frappe.db.commit()
	return True


# ---------------------------------------------------------------- customers -> eld_dealers
def push_customers(client, s):
	customers = frappe.get_all(
		"Customer", filters={"beatplan_sync": 1},
		fields=["name", "customer_name", "beatplan_id", "beatplan_area", "mobile_no", "disabled"])
	if not customers:
		return log("Customers", "No customers marked as Beatplan dealers")
	areas = area_ids(client)
	existing = client.select("eld_dealers", {"select": "id,name_normalized,area_id"})
	by_key = {(r["name_normalized"], r["area_id"]): r["id"] for r in existing if r.get("name_normalized")}
	by_name = {}
	for r in existing:
		by_name.setdefault(r.get("name_normalized"), r["id"])
	known = {r["id"] for r in existing}

	rows, created, updated, notes = [], 0, 0, []
	for c in customers:
		area_name = c.beatplan_area or s.default_area or ""
		area_id = areas.get(norm_area(area_name))
		if area_name and area_id is None:
			notes.append(f"Area '{area_name}' not found in Beatplan for {c.customer_name}; sent without area.")
		key = norm_name(c.customer_name)
		bp_id = c.beatplan_id
		if not bp_id:
			# Link to a dealer the reps already created, before making a new one.
			bp_id = by_key.get((key, area_id)) or by_name.get(key) or str(uuid.uuid4())
			frappe.db.set_value("Customer", c.name, "beatplan_id", bp_id, update_modified=False)
		if bp_id in known:
			updated += 1
		else:
			created += 1
		rows.append({
			"id": bp_id,
			"name": " ".join((c.customer_name or "").split()),
			"name_normalized": key,
			"phone": c.mobile_no or None,
			"area_id": area_id,
			"status": "inactive" if c.disabled else "active",
			"updated_at": now_datetime().isoformat(),
		})
	for start in range(0, len(rows), 500):
		client.upsert("eld_dealers", rows[start:start + 500], on_conflict="id")
	return log("Customers", "Customers sent to Beatplan", created=created, updated=updated, notes=notes)


def area_ids(client):
	return {norm_area(r["area_name"]): r["id"] for r in client.select("areas", {"select": "id,area_name"})}


# ---------------------------------------------------------------- items -> products
def item_pack(item):
	return (item.beatplan_pack or item.stock_uom or "").strip()


def item_label(item):
	"""The product name exactly as Beatplan writes it on order lines: 'Name (pack)'."""
	name, pack = (item.item_name or item.name).strip(), item_pack(item)
	if pack and not name.endswith(f"({pack})"):
		return f"{name} ({pack})"
	return name


def label_map():
	result = {}
	for it in frappe.get_all("Item", filters={"beatplan_sync": 1},
	                         fields=["name", "item_name", "beatplan_pack", "stock_uom"]):
		for key in (item_label(it), (it.item_name or it.name).strip()):
			result.setdefault(key.lower(), it.name)
	return result


def push_items(client, s):
	items = frappe.get_all(
		"Item", filters={"beatplan_sync": 1},
		fields=["name", "item_name", "beatplan_pack", "stock_uom", "beatplan_id", "disabled", "is_sales_item"])
	if not items:
		return log("Items", "No items marked 'Sell in Beatplan'")
	rows = [{
		"sku": it.name,
		"pack": item_pack(it),
		"display_name": (it.item_name or it.name).strip(),
		"is_active": bool(not it.disabled and it.is_sales_item),
		"updated_at": now_datetime().isoformat(),
	} for it in items]
	result = client.upsert("products", rows, on_conflict="sku,pack")
	ids = {(r["sku"], r["pack"]): r["id"] for r in result}
	created, new_ids = 0, []
	for it in items:
		bp_id = ids.get((it.name, item_pack(it)))
		if bp_id and it.beatplan_id != bp_id:
			if not it.beatplan_id:
				created += 1
				new_ids.append(bp_id)
			frappe.db.set_value("Item", it.name, "beatplan_id", bp_id, update_modified=False)
	if new_ids and s.items_all_areas:
		areas = client.select("areas", {"select": "area_name", "active": "is.true"})
		visibility = [{"area_name": a["area_name"], "product_id": pid, "is_active": True}
		              for pid in new_ids for a in areas]
		for start in range(0, len(visibility), 500):
			client.upsert("product_area_visibility", visibility[start:start + 500], on_conflict="area_name,product_id")
	return log("Items", "Items sent to Beatplan", created=created, updated=len(items) - created)


# ---------------------------------------------------------------- orders -> Sales Order
def pull_orders(client, s):
	company = s.company or frappe.defaults.get_user_default("Company")
	statuses = [x.strip() for x in (s.order_statuses or DEFAULT_STATUSES).split(",")
	            if x.strip() and x.strip() != "UNDER_REVIEW"]
	rows = client.select("sales_orders", {
		"select": "id,order_ref,dealer_name,product_name,quantity,unit_price,total_amount,"
		          "discount_policy,notes,area,created_at,status",
		"status": "in.({})".format(",".join(statuses)),
		"created_at": f"gte.{since(s)}",
		"order": "created_at.asc",
	})
	orders = OrderedDict()
	for r in rows:
		orders.setdefault(r.get("order_ref") or r["id"], []).append(r)
	already = set(frappe.get_all("Sales Order", filters={"beatplan_order_ref": ["in", list(orders) or [""]]},
	                             pluck="beatplan_order_ref"))
	labels = label_map()
	created, skipped, notes = 0, 0, []
	for ref, lines in orders.items():
		if ref in already:
			continue
		first = lines[0]
		missing = sorted({ln["product_name"] for ln in lines if (ln.get("product_name") or "").lower() not in labels})
		if missing:
			skipped += 1
			notes.append(f"Order {ref} skipped: item(s) not linked in ERPNext: {', '.join(missing)}")
			continue
		customer = customer_for_name(first.get("dealer_name"), s)
		if not customer:
			skipped += 1
			notes.append(f"Order {ref} skipped: no customer named '{first.get('dealer_name')}'.")
			continue
		order_date = getdate(get_datetime((first.get("created_at") or nowdate())[:19].replace("T", " ")))
		items = []
		for ln in lines:
			qty = ln.get("quantity") or 0
			row = {"item_code": labels[ln["product_name"].lower()], "qty": qty, "delivery_date": order_date}
			price = float(ln.get("unit_price") or 0)
			total = float(ln.get("total_amount") or 0)
			if not price and total and qty:
				price = total / qty
			if price:
				row["rate"] = price
			if ln.get("discount_policy"):
				row["description"] = f"{ln['product_name']}<br>Discount policy: {ln['discount_policy']}"
			items.append(row)
		frappe.db.savepoint("bp_order")
		try:
			so = frappe.get_doc({
				"doctype": "Sales Order",
				"customer": customer,
				"company": company,
				"transaction_date": order_date,
				"delivery_date": order_date,
				"po_no": ref,
				"beatplan_order_ref": ref,
				"items": items,
			})
			so.flags.ignore_permissions = True
			so.insert()
			note_bits = [n for n in {ln.get("notes") for ln in lines} if n]
			if first.get("area"):
				note_bits.append(f"Area: {first['area']}")
			if note_bits:
				so.add_comment("Comment", "Beatplan: " + " | ".join(note_bits))
			if s.submit_orders:
				so.submit()
			created += 1
		except Exception as exc:  # keep importing the other orders
			frappe.db.rollback(save_point="bp_order")
			frappe.log_error(title=f"Beatplan order {ref}")
			skipped += 1
			notes.append(f"Order {ref} failed: {exc}")
	return log("Orders", "Orders imported from Beatplan", created=created, skipped=skipped, notes=notes)


def customer_for_name(name, s, beatplan_id=None):
	if beatplan_id:
		found = frappe.db.get_value("Customer", {"beatplan_id": beatplan_id}, "name")
		if found:
			return found
	key = norm_name(name)
	if not key:
		return None
	# 'green%valley%traders' finds the name whatever the spacing; then compare exactly.
	pattern = "%".join(key.split())
	for extra in ({"beatplan_sync": 1}, {}):
		for c in frappe.get_all("Customer", filters={"customer_name": ["like", pattern], **extra},
		                        fields=["name", "customer_name", "beatplan_id"], limit=20):
			if norm_name(c.customer_name) == key:
				if beatplan_id and not c.beatplan_id:
					frappe.db.set_value("Customer", c.name, "beatplan_id", beatplan_id, update_modified=False)
				return c.name
	if not s.create_customers:
		return None
	group = frappe.db.get_single_value("Selling Settings", "customer_group") or \
		frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
	territory = frappe.db.get_single_value("Selling Settings", "territory") or \
		frappe.db.get_value("Territory", {"is_group": 0}, "name")
	doc = frappe.get_doc({
		"doctype": "Customer", "customer_name": (name or "").strip(), "customer_type": "Company",
		"customer_group": group, "territory": territory, "beatplan_sync": 1, "beatplan_id": beatplan_id,
	})
	doc.flags.ignore_permissions = True
	doc.insert()
	return doc.name


# ---------------------------------------------------------------- payments -> Payment Entry
def pull_payments(client, s):
	from erpnext.accounts.party import get_party_account

	company = s.company or frappe.defaults.get_user_default("Company")
	rows = client.select("payments", {
		"select": "id,amount,mode,received_at,created_at,payer_name,notes,dealer_id",
		"status": "eq.validated",
		"verified": "is.true",
		"deleted_at": "is.null",
		"dealer_id": "not.is.null",
		"created_at": f"gte.{since(s)}",
		"order": "created_at.asc",
	})
	already = set(frappe.get_all("Payment Entry",
	                             filters={"beatplan_payment_id": ["in", [r["id"] for r in rows] or [""]]},
	                             pluck="beatplan_payment_id"))
	todo = [r for r in rows if r["id"] not in already]
	if not todo:
		return log("Collections", "Collections imported from Beatplan")
	dealer_ids = sorted({r["dealer_id"] for r in todo})
	names = {}
	for start in range(0, len(dealer_ids), 100):
		chunk = dealer_ids[start:start + 100]
		for d in client.select("eld_dealers", {"select": "id,name", "id": "in.({})".format(",".join(chunk))}):
			names[d["id"]] = d["name"]
	paid_to = receiving_account(s, company)
	created, skipped, notes = 0, 0, []
	for r in todo:
		customer = customer_for_name(names.get(r["dealer_id"]), s, beatplan_id=r["dealer_id"])
		if not customer:
			skipped += 1
			notes.append(f"Collection {r['id']} skipped: dealer not found.")
			continue
		when = getdate(get_datetime((r.get("received_at") or r.get("created_at") or nowdate())[:19].replace("T", " ")))
		amount = float(r["amount"])
		frappe.db.savepoint("bp_payment")
		try:
			pe = frappe.get_doc({
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"company": company,
				"posting_date": when,
				"mode_of_payment": s.mode_of_payment,
				"party_type": "Customer",
				"party": customer,
				"paid_from": get_party_account("Customer", customer, company),
				"paid_to": paid_to,
				"paid_amount": amount,
				"received_amount": amount,
				"source_exchange_rate": 1,
				"target_exchange_rate": 1,
				"reference_no": f"Beatplan {r['id'][:8]}",
				"reference_date": when,
				"custom_remarks": 1,
				"remarks": " / ".join(x for x in ("Beatplan collection", r.get("mode"), r.get("payer_name")) if x),
				"beatplan_payment_id": r["id"],
			})
			pe.flags.ignore_permissions = True
			pe.insert()
			if s.submit_payments:
				pe.submit()
			created += 1
		except Exception as exc:
			frappe.db.rollback(save_point="bp_payment")
			frappe.log_error(title=f"Beatplan collection {r['id']}")
			skipped += 1
			notes.append(f"Collection {r['id']} failed: {exc}")
	return log("Collections", "Collections imported from Beatplan", created=created, skipped=skipped, notes=notes)


def receiving_account(s, company):
	if s.mode_of_payment:
		acc = frappe.db.get_value("Mode of Payment Account",
		                          {"parent": s.mode_of_payment, "company": company}, "default_account")
		if acc:
			return acc
	return frappe.get_cached_value("Company", company, "default_cash_account") or \
		frappe.get_cached_value("Company", company, "default_bank_account")


# ---------------------------------------------------------------- invoice numbers -> sales_orders
def push_invoice_numbers(client, s):
	orders = frappe.get_all("Sales Order",
	                        filters={"beatplan_order_ref": ["is", "set"], "beatplan_invoice_pushed": 0, "docstatus": 1},
	                        fields=["name", "beatplan_order_ref"])
	updated = 0
	for so in orders:
		invoices = frappe.get_all(
			"Sales Invoice Item", filters={"sales_order": so.name, "docstatus": 1},
			pluck="parent", distinct=True)
		invoices = [i for i in invoices if not frappe.db.get_value("Sales Invoice", i, "is_return")]
		if not invoices:
			continue
		client.update("sales_orders", {"order_ref": f"eq.{so.beatplan_order_ref}", "invoice_no": "is.null"},
		              {"invoice_no": ", ".join(sorted(invoices))})
		frappe.db.set_value("Sales Order", so.name, "beatplan_invoice_pushed", 1, update_modified=False)
		updated += 1
	return log("Invoices", "Invoice numbers sent to Beatplan", updated=updated)

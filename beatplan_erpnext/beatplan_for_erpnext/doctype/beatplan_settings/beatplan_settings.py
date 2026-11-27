import frappe
from frappe import _
from frappe.model.document import Document

from beatplan_erpnext.client import BeatplanClient, BeatplanError


class BeatplanSettings(Document):
	pass


@frappe.whitelist()
def test_connection():
	frappe.only_for("System Manager")
	settings = frappe.get_single("Beatplan Settings")
	try:
		BeatplanClient(settings.supabase_url, settings.get_password("service_key", raise_exception=False)).ping()
	except BeatplanError as exc:
		frappe.throw(str(exc), title=_("Beatplan"))
	return _("Connected to Beatplan.")


@frappe.whitelist()
def sync_now():
	frappe.only_for("System Manager")
	from beatplan_erpnext.sync import run_all

	run_all()
	return _("Sync finished. See Beatplan Sync Log.")

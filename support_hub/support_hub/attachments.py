"""Ticket attachments: private files, always tied to a message so visibility follows the message."""

import os
import re

import frappe
from frappe import _

MAX_BYTES = 10 * 1024 * 1024
MAX_PER_TICKET = 30
# No html, svg or script types: these files are opened by other people.
EXTENSIONS = frozenset(
	"pdf png jpg jpeg webp gif docx xlsx pptx csv txt log mp3 m4a ogg webm wav mp4".split()
)


def clean_name(filename):
	name = os.path.basename(str(filename or "").replace("\\", "/"))
	name = re.sub(r"[\x00-\x1f<>:\"|?*#%]", "_", name).strip(" .")
	stem, ext = os.path.splitext(name)
	if not stem or ext[1:].lower() not in EXTENSIONS:
		frappe.throw(_("This file type is not allowed."))
	return stem[:100] + ext.lower()


def save(ticket_name, filename, content):
	filename = clean_name(filename)
	if not content:
		frappe.throw(_("The file is empty."))
	if len(content) > MAX_BYTES:
		frappe.throw(_("Files can be at most {0} MB.").format(MAX_BYTES // (1024 * 1024)))
	attached = {"attached_to_doctype": "Support Ticket", "attached_to_name": ticket_name}
	if frappe.db.count("Support Message", {"ticket": ticket_name, "attachment": ["is", "set"]}) >= MAX_PER_TICKET:
		frappe.throw(_("This request already has the maximum number of files."))
	doc = frappe.get_doc(dict(attached, doctype="File", file_name=filename, content=content, is_private=1))
	doc.insert(ignore_permissions=True)
	return doc

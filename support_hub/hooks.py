app_name = "support_hub"
app_title = "Support Hub"
app_publisher = "Hazem"
app_description = "Customer support ticketing with Round Robin, Hold history and audit trail"
app_email = "hazemsharaf56@gmail.com"
app_license = "mit"
required_apps = ["frappe", "erpnext"]

add_to_apps_screen = [
    {
        "name": "support_hub",
        "logo": "/assets/support_hub/images/support-hub.svg",
        "title": "Support Hub",
        "route": "/support-agent",
        "has_permission": "support_hub.support_hub.permissions.has_app_permission",
    }
]

after_install = "support_hub.support_hub.install.after_install"

permission_query_conditions = {
    "Support Ticket": "support_hub.support_hub.permissions.ticket_query_conditions",
    "Support Call": "support_hub.support_hub.permissions.call_query_conditions",
    "Support Message": "support_hub.support_hub.permissions.message_query_conditions",
    "Support Hold History": "support_hub.support_hub.permissions.hold_query_conditions",
    "Support Ticket Audit": "support_hub.support_hub.permissions.audit_query_conditions",
}

has_permission = {
    "Support Ticket": "support_hub.support_hub.permissions.ticket_has_permission",
    "Support Call": "support_hub.support_hub.permissions.call_has_permission",
    "Support Message": "support_hub.support_hub.permissions.child_has_permission",
    "Support Hold History": "support_hub.support_hub.permissions.child_has_permission",
    "Support Ticket Audit": "support_hub.support_hub.permissions.child_has_permission",
}

doc_events = {
    "Support Hub Settings": {"validate": "support_hub.brand.check_logo_files"},
    "User": {"on_update": "support_hub.support_hub.doctype.support_team.support_team.on_user_update"},
}

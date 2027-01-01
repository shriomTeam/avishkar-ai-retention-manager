"""What a signed-in clinic user may do. One list, used by the API guards, the roles screen and the web app.

Owners have everything. "Front desk" (stored as `staff`) has a fixed set. An owner can make more roles from GRANTABLE.
Managing the team and roles stays with owners: a custom role can never give anyone more rights. Anonymising a
patient and setting WhatsApp rates stay with owners too.
"""

PATIENTS_VIEW = "patients.view"
MESSAGES_SEND = "messages.send"
MESSAGES_BULK_SEND = "messages.bulk_send"
DNC_SET = "dnc.set"
DNC_LIFT = "dnc.lift"
REPORTS_VIEW = "reports.view"
AUDIT_VIEW = "audit.view"
AUDIT_EXPORT = "audit.export"
TEMPLATES_MANAGE = "templates.manage"
DATA_IMPORT = "data.import"
CONNECTIONS_MANAGE = "connections.manage"
SETTINGS_MANAGE = "settings.manage"
TEAM_MANAGE = "team.manage"  # owners only, never part of a custom role
PATIENTS_ANONYMISE = "patients.anonymise"  # owners only: it cannot be undone
PATIENTS_EXPORT = "patients.export"  # owners only: everything held about one patient, in one file
WHATSAPP_RATES = "whatsapp.rates"  # owners only: the prices WhatsApp costs are worked out from

GRANTABLE = (PATIENTS_VIEW, MESSAGES_SEND, MESSAGES_BULK_SEND, DNC_SET, DNC_LIFT, REPORTS_VIEW, AUDIT_VIEW,
             AUDIT_EXPORT, TEMPLATES_MANAGE, DATA_IMPORT, CONNECTIONS_MANAGE, SETTINGS_MANAGE)
OWNER = frozenset(GRANTABLE) | {TEAM_MANAGE, PATIENTS_ANONYMISE, PATIENTS_EXPORT, WHATSAPP_RATES}
FRONT_DESK = frozenset({PATIENTS_VIEW, MESSAGES_SEND, DNC_SET, REPORTS_VIEW, AUDIT_VIEW})

# A permission that is no use without another one brings it along.
IMPLIES = {
    MESSAGES_SEND: (PATIENTS_VIEW,), MESSAGES_BULK_SEND: (PATIENTS_VIEW,), DNC_SET: (PATIENTS_VIEW,),
    DNC_LIFT: (DNC_SET, PATIENTS_VIEW), TEMPLATES_MANAGE: (PATIENTS_VIEW,), DATA_IMPORT: (PATIENTS_VIEW,),
    # The log and its exports name patients, so reading it needs patient access.
    AUDIT_VIEW: (PATIENTS_VIEW,), AUDIT_EXPORT: (AUDIT_VIEW, PATIENTS_VIEW),
}


# A route reaches patient data when its permission is, or brings along, "see patients". Derived rather than
# listed, so adding to IMPLIES keeps the access log honest without anyone remembering this line.
TOUCHES_PATIENTS = frozenset(
    {p for p in GRANTABLE if p == PATIENTS_VIEW or PATIENTS_VIEW in IMPLIES.get(p, ())}
    | {PATIENTS_ANONYMISE, PATIENTS_EXPORT}
)


def expand(chosen) -> list[str]:
    """The chosen permissions and what they need, in the order of GRANTABLE. Unknown names raise ValueError."""
    want = set(chosen)
    unknown = want - set(GRANTABLE)
    if unknown:
        raise ValueError(f"Unknown permission: {', '.join(sorted(unknown))}")
    for name in list(want):
        want.update(IMPLIES.get(name, ()))
    return [p for p in GRANTABLE if p in want]


def effective(role: str, custom: list | None) -> frozenset[str]:
    """Permissions of a user. Anything unknown gets nothing."""
    if role == "owner":
        return OWNER
    # An Avishkar person who opened the clinic from /admin. Never stored on a user: only a support session
    # carries it, and every request re-checks that the person and the clinic still allow it.
    # "support" stays empty on purpose (a clinic role of that name must grant nothing), so this one is its own.
    if role == "platform":
        return OWNER
    if role == "staff":
        return FRONT_DESK
    if role == "custom":
        return frozenset(custom or ()) & frozenset(GRANTABLE)
    return frozenset()

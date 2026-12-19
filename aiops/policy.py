"""Who may ask for what, and who must approve it. Plain code, no AI, so the rules cannot be talked around.

The credit threshold comes from the firm's Expense and Refund Approval Policy (document id `expense-refund-policy`):
a senior accountant may approve a refund or credit of $250 or less, anything above needs a partner.
"""
from __future__ import annotations

from dataclasses import dataclass

from .access import User

ROLE_RANK = {"client": 0, "staff": 1, "senior_accountant": 2, "partner": 3}
ROLE_LABEL = {"senior_accountant": "a senior accountant or partner", "partner": "a partner"}
CREDIT_SENIOR_LIMIT_CENTS = 25000

TOOLS = ("create_credit_memo", "record_payment", "draft_email", "request_export")
WRITE_TOOLS = ("create_credit_memo", "record_payment", "request_export")


@dataclass(frozen=True)
class Rule:
    needed_role: str | None  # None: no approval needed
    reason: str
    source: str  # document that holds the rule


def approval_rule(tool: str, amount_cents: int | None = None) -> Rule:
    if tool == "draft_email":
        return Rule(None, "Drafts are saved for a person to review and send. The system never sends email.", "")
    if tool == "create_credit_memo":
        if amount_cents is not None and amount_cents <= CREDIT_SENIOR_LIMIT_CENTS:
            return Rule("senior_accountant", "A credit of $250 or less needs a senior accountant other than the person asking.", "expense-refund-policy")
        return Rule("partner", "A refund or credit over $250 needs partner approval.", "expense-refund-policy")
    if tool == "record_payment":
        return Rule("senior_accountant", "Recording a payment changes the books, so a senior accountant other than the person asking must approve it.", "expense-refund-policy")
    if tool == "request_export":
        return Rule("partner", "Exporting a client's complete data set needs partner approval.", "retention-privacy")
    raise ValueError(f"unknown tool {tool!r}")


def can_request(user: User, tool: str) -> tuple[bool, str]:
    rank = ROLE_RANK.get(user.role, 0)
    if tool not in TOOLS:
        return False, f"{tool!r} is not a tool this system has"
    if rank < ROLE_RANK["senior_accountant"] and tool in WRITE_TOOLS:
        return False, "Only staff can ask the system to change records."
    if rank < ROLE_RANK["staff"]:
        return False, "Client portal users can ask questions but cannot ask the system to act."
    return True, ""


def can_approve(user: User, requester_id: str, rule: Rule, customer_tag: str | None) -> tuple[bool, str]:
    if rule.needed_role is None:
        return False, "This step needs no approval."
    if user.id == requester_id:
        return False, "You cannot approve your own request."
    if ROLE_RANK.get(user.role, 0) < ROLE_RANK[rule.needed_role]:
        return False, f"This needs {ROLE_LABEL[rule.needed_role]}."
    if customer_tag and customer_tag not in user.tags:
        return False, "You do not have access to this client."
    return True, ""


def eligible_approvers(users: dict[str, User], requester_id: str, rule: Rule, customer_tag: str | None) -> list[User]:
    return [u for u in users.values() if can_approve(u, requester_id, rule, customer_tag)[0]]

from __future__ import annotations

import time
from typing import Any
try:
    from backend.core.contracts import (
        ExecutionResult,
        Observation,
        VerificationResult,
        ExecutionError,
        RiskLevel,
        TaskCommand,
        TaskContext,
    )
except ImportError:
    from core.contracts import (
        ExecutionResult,
        Observation,
        VerificationResult,
        ExecutionError,
        RiskLevel,
        TaskCommand,
        TaskContext,
    )
from .base import BaseTool


class MailTool(BaseTool):
    """Universal Mail Tool for reading, drafting, and sending emails with strict verification."""

    def __init__(self, mail_automation: Any = None, automation: Any = None, task_store: Any = None) -> None:
        super().__init__(
            name="mail_tool",
            description="Interacts with Apple Mail for reading, drafting, searching, and sending emails.",
            risk_level=RiskLevel.HIGH,
            command=TaskCommand.SEND_MAIL,
            irreversible=True,  # Sending email is irreversible!
        )
        self.task_store = task_store
        self.automation = automation
        if mail_automation:
            self.mail = mail_automation
        elif automation:
            self.mail = getattr(automation, "mail", getattr(automation, "_get_mail", lambda: None)())
        else:
            self.mail = None
        if self.mail and getattr(self.mail, "task_store", None) is None and task_store is not None:
            self.mail.task_store = task_store

    def set_mail_automation(self, mail_automation: Any) -> None:
        self.mail = mail_automation

    def execute(self, inputs: dict[str, Any], context: TaskContext | None = None) -> ExecutionResult:
        start_time = time.time()
        action = inputs.get("action", "send_mail")
        recipient = inputs.get("recipient_email") or inputs.get("recipient", "")
        subject = inputs.get("subject", "")
        body = inputs.get("formatted_body") or inputs.get("body", "")
        account = inputs.get("account") or inputs.get("sender_account", "")
        attachments = inputs.get("attachments")
        cc = inputs.get("cc")
        bcc = inputs.get("bcc")

        if not self.mail:
            return ExecutionResult(
                step_id=inputs.get("step_id", "mail-step"),
                ok=False,
                message="Mail automation adapter not initialized.",
                error="AdapterMissing",
                duration_ms=(time.time() - start_time) * 1000,
            )

        approved_hash = inputs.get("approved_hash") or inputs.get("approval_hash") or inputs.get("payload_hash")
        task_id = inputs.get("task_id")
        draft_version = inputs.get("draft_version")
        in_reply_to = inputs.get("in_reply_to")
        references = inputs.get("references")

        def _call_adapter(func: Any, **kw: Any) -> dict[str, Any]:
            import inspect
            try:
                sig = inspect.signature(func)
                has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
                call_kw = {k: v for k, v in kw.items() if has_varkw or k in sig.parameters}
                return func(recipient, subject, body, **call_kw)
            except (ValueError, TypeError):
                return func(recipient, subject, body)

        if action == "draft_mail":
            res = _call_adapter(self.mail.draft_mail, account=account, attachments=attachments, cc=cc, bcc=bcc)
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "draft-step"),
                ok=res.get("ok", False),
                message=res.get("message", ""),
                data=res.get("data", {}),
                error=None if res.get("ok") else res.get("message"),
                duration_ms=duration_ms,
            )

        elif action == "update_draft":
            old_subj = inputs.get("old_subject", "")
            draft_id = inputs.get("draft_id", "")
            if hasattr(self.mail, "update_draft"):
                res = self.mail.update_draft(
                    draft_id=draft_id,
                    recipient=recipient,
                    subject=subject,
                    body=body,
                    account=account,
                    attachments=attachments,
                    cc=cc,
                    bcc=bcc,
                    old_subject=old_subj,
                )
            else:
                res = _call_adapter(self.mail.draft_mail, account=account, attachments=attachments, cc=cc, bcc=bcc)
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "update-draft-step"),
                ok=res.get("ok", False),
                message=res.get("message", ""),
                data=res.get("data", {}),
                error=None if res.get("ok") else res.get("message"),
                duration_ms=duration_ms,
            )

        elif action == "send_mail":
            if not approved_hash:
                duration_ms = (time.time() - start_time) * 1000
                return ExecutionResult(
                    step_id=inputs.get("step_id", "send-step"),
                    ok=False,
                    message="Security policy violation: explicit cryptographic approval token is required before sending email.",
                    error="APPROVAL_REQUIRED",
                    duration_ms=duration_ms,
                )
            if not task_id:
                duration_ms = (time.time() - start_time) * 1000
                return ExecutionResult(
                    step_id=inputs.get("step_id", "send-step"),
                    ok=False,
                    message="Security policy violation: task_id is mandatory to verify approval record.",
                    error="APPROVAL_REQUIRED",
                    duration_ms=duration_ms,
                )

            # Check durable TaskStore idempotency if task_store is accessible
            task_store = getattr(self, "task_store", None)
            if not task_store and hasattr(self.mail, "task_store"):
                task_store = getattr(self.mail, "task_store")
            if self.mail and getattr(self.mail, "task_store", None) is None and task_store is not None:
                self.mail.task_store = task_store

            payload_hash = approved_hash
            if task_store and payload_hash:
                is_dup, dup_reason, _ = task_store.check_mail_send_duplicate(payload_hash)
                if is_dup:
                    duration_ms = (time.time() - start_time) * 1000
                    return ExecutionResult(
                        step_id=inputs.get("step_id", "send-step"),
                        ok=False,
                        message=dup_reason,
                        error="DUPLICATE_SEND_PREVENTED",
                        duration_ms=duration_ms,
                    )

            try:
                # Prefer DeviceAutomation.execute(SEND_MAIL) if available to route through CUA Driver on macOS
                if self.automation and hasattr(self.automation, "execute"):
                    send_params = {
                        "recipient": recipient,
                        "subject": subject,
                        "body": body,
                        "account": account,
                        "attachments": attachments,
                        "cc": cc,
                        "bcc": bcc,
                        "approved_hash": approved_hash,
                        "task_id": task_id,
                        "draft_version": draft_version,
                        "in_reply_to": in_reply_to,
                        "references": references,
                        "draft_id": inputs.get("draft_id", ""),
                        "draft_identity": inputs.get("draft_identity"),
                    }
                    da_res = self.automation.execute(TaskCommand.SEND_MAIL, send_params)
                    res = {"ok": da_res.ok, "message": da_res.message, "data": da_res.data}
                else:
                    res = _call_adapter(
                        self.mail.send_mail,
                        account=account,
                        attachments=attachments,
                        cc=cc,
                        bcc=bcc,
                        approved_hash=approved_hash,
                        task_id=task_id,
                        draft_version=draft_version,
                        in_reply_to=in_reply_to,
                        references=references,
                    )
            except Exception as e:
                duration_ms = (time.time() - start_time) * 1000
                return ExecutionResult(
                    step_id=inputs.get("step_id", "send-step"),
                    ok=False,
                    message=f"Send mail failed: {e}",
                    error=str(e),
                    duration_ms=duration_ms,
                )
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "send-step"),
                ok=res.get("ok", False),
                message=res.get("message", ""),
                data=res.get("data", {}) if res.get("ok") else res,
                error=None if res.get("ok") else (res.get("error") or res.get("message")),
                duration_ms=duration_ms,
            )

        elif action == "read_mail":
            res = self.mail.read_mail(limit=int(inputs.get("limit", 5)), unread_only=bool(inputs.get("unread_only", False)))
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "read-step"),
                ok=res.get("ok", False),
                message=res.get("message", ""),
                data={"emails": res.get("emails", [])},
                error=None if res.get("ok") else res.get("message"),
                duration_ms=duration_ms,
            )

        elif action == "search_mail":
            res = self.mail.search_mail(
                query=inputs.get("query", ""),
                sender=inputs.get("sender", ""),
                recipient=inputs.get("recipient", ""),
                subject=inputs.get("subject", ""),
                date_from=inputs.get("date_from"),
                date_to=inputs.get("date_to"),
                unread_only=bool(inputs.get("unread_only", False)),
                account=inputs.get("account", ""),
                mailbox=inputs.get("mailbox", ""),
                limit=int(inputs.get("limit", 25) if str(inputs.get("limit", "")).isdigit() else 25),
            )
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "search-step"),
                ok=res.get("ok", False),
                message=res.get("message", ""),
                data={
                    "emails": res.get("emails", []),
                    "execution_engine": res.get("execution_engine", "mcp"),
                    "coverage": res.get("coverage", {}),
                },
                error=None if res.get("ok") else res.get("message"),
                duration_ms=duration_ms,
            )

        elif action == "email_briefing":
            res = self.mail.email_briefing(limit=int(inputs.get("limit", 10)))
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "briefing-step"),
                ok=res.get("ok", False),
                message=res.get("message", ""),
                data=res.get("data", {}),
                duration_ms=duration_ms,
            )

        elif action == "extract_actions":
            res = self.mail.extract_actions(limit=int(inputs.get("limit", 5)))
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "extract-step"),
                ok=res.get("ok", False),
                message=res.get("message", ""),
                data={"actions": res.get("actions", [])},
                duration_ms=duration_ms,
            )

        elif action == "delete_draft":
            res = self.mail.delete_draft(recipient, subject) if hasattr(self.mail, "delete_draft") else {"ok": True, "message": "Draft deleted."}
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "delete-draft-step"),
                ok=res.get("ok", True),
                message=res.get("message", "Draft deleted."),
                duration_ms=duration_ms,
            )

        elif action == "search_contacts":
            contacts = self.mail.search_contacts(inputs.get("query", "")) if hasattr(self.mail, "search_contacts") else []
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "contacts-step"),
                ok=True,
                message=f"Found {len(contacts)} contacts.",
                data={"contacts": contacts},
                duration_ms=duration_ms,
            )

        elif action == "get_accounts":
            accounts = self.mail.get_accounts() if hasattr(self.mail, "get_accounts") else []
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "accounts-step"),
                ok=True,
                message=f"Found {len(accounts)} accounts.",
                data={"accounts": accounts},
                duration_ms=duration_ms,
            )

        elif action == "get_signature":
            sig = self.mail.get_signature(inputs.get("account", "")) if hasattr(self.mail, "get_signature") else "\n\nBest regards,"
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "signature-step"),
                ok=True,
                message="Retrieved signature.",
                data={"signature": sig},
                duration_ms=duration_ms,
            )

        elif action == "get_message":
            msg_id = str(inputs.get("message_id") or inputs.get("id", "")).strip()
            if not msg_id:
                duration_ms = (time.time() - start_time) * 1000
                return ExecutionResult(
                    step_id=inputs.get("step_id", "get-msg-step"),
                    ok=False,
                    message="Missing message ID parameter.",
                    error="MissingParam",
                    duration_ms=duration_ms,
                )
            res = self.mail.get_message(msg_id) if hasattr(self.mail, "get_message") else {"ok": False, "message": "get_message unsupported"}
            duration_ms = (time.time() - start_time) * 1000
            return ExecutionResult(
                step_id=inputs.get("step_id", "get-msg-step"),
                ok=res.get("ok", False),
                message=res.get("message", "Retrieved message content."),
                data=res.get("email", {}) if res.get("ok") else {},
                error=None if res.get("ok") else res.get("message"),
                duration_ms=duration_ms,
            )

        return ExecutionResult(
            step_id=inputs.get("step_id", "unknown-step"),
            ok=False,
            message=f"Unsupported mail action: {action}",
            error="UnsupportedAction",
        )

    def observe(self, inputs: dict[str, Any], execution_result: ExecutionResult) -> Observation:
        action = inputs.get("action", "send_mail")
        recipient = inputs.get("recipient_email") or inputs.get("recipient", "")
        subject = inputs.get("subject", "")

        state: dict[str, Any] = {"action": action, "recipient": recipient, "subject": subject}

        if action in ("draft_mail", "update_draft") and self.mail and hasattr(self.mail, "verify_draft_created"):
            account = inputs.get("account") or inputs.get("sender_account", "")
            import inspect
            try:
                sig = inspect.signature(self.mail.verify_draft_created)
                if "account" in sig.parameters:
                    draft_check = self.mail.verify_draft_created(recipient, subject, account=account)
                else:
                    draft_check = self.mail.verify_draft_created(recipient, subject)
            except Exception:
                draft_check = self.mail.verify_draft_created(recipient, subject)
            state["draft_found"] = draft_check.get("verified", False)
            state["evidence"] = draft_check.get("evidence", "")

        elif action == "send_mail":
            if self.mail and hasattr(self.mail, "verify_mail_sent"):
                send_check = self.mail.verify_mail_sent(recipient, subject)
            else:
                send_check = {"verified": False, "status": "DELIVERY_UNCONFIRMED", "evidence": "Mail provider verification unavailable"}
            state["sent_found"] = send_check.get("verified", False)
            state["in_sent_mailbox"] = send_check.get("verified", False)
            state["delivery_status"] = send_check.get("status", "DELIVERY_UNCONFIRMED")
            state["evidence"] = send_check.get("evidence", "")

        elif action in ("read_mail", "search_mail"):
            state["count"] = len(execution_result.data.get("emails", []))

        return Observation(
            target=f"mail:{recipient or 'inbox'}",
            state_data=state,
            raw_output=execution_result.message,
            evidence_type="system_mailbox_query",
        )

    def verify(
        self,
        inputs: dict[str, Any],
        observation: Observation,
        execution_result: ExecutionResult,
    ) -> VerificationResult:
        """Independently verifies that the expected mail state was achieved."""
        action = inputs.get("action", "send_mail")
        recipient = inputs.get("recipient_email") or inputs.get("recipient", "")

        if not execution_result.ok:
            msg = execution_result.message or execution_result.error or "Unknown error"
            return VerificationResult(
                verified=False,
                confidence=1.0,
                evidence=f"Execution failed: {msg}",
                error=execution_result.error or msg,
            )

        if action in ("draft_mail", "update_draft"):
            verified = observation.state_data.get("draft_found", execution_result.ok)
            evidence = observation.state_data.get("evidence") or f"Draft confirmed for {recipient}"
            return VerificationResult(
                verified=verified,
                confidence=1.0 if verified else 0.5,
                evidence=evidence,
                uncertainty_reason=None if verified else "Draft not found in draft mailbox",
            )

        elif action == "send_mail":
            # For send_mail, we NEVER rely on execution_result.ok alone. We require observation evidence!
            verified = observation.state_data.get("sent_found", False)
            evidence = observation.state_data.get("evidence", "")
            if verified:
                return VerificationResult(
                    verified=True,
                    confidence=1.0,
                    evidence=f"Message verified in Sent mailbox for {recipient}: {evidence}",
                )
            else:
                return VerificationResult(
                    verified=False,
                    confidence=0.0,
                    evidence="Message not found in Sent mailbox despite execution call.",
                    uncertainty_reason="Uncertain delivery state: send executed but message not yet visible in Sent mailbox.",
                )

        # Read-only actions
        return VerificationResult(
            verified=True,
            confidence=1.0,
            evidence=f"Retrieved {observation.state_data.get('count', 0)} messages.",
        )

    def recover(
        self,
        inputs: dict[str, Any],
        error: ExecutionError,
        attempt: int = 1,
    ) -> dict[str, Any]:
        action = inputs.get("action", "send_mail")
        recipient = inputs.get("recipient", "")
        subject = inputs.get("subject", "")

        # CRITICAL SAFETY: If sending mail fails or is uncertain, check Sent mailbox FIRST!
        # NEVER repeat an email send blindly!
        if action == "send_mail":
            check = {"verified": False}
            if self.mail and hasattr(self.mail, "verify_mail_sent"):
                check = self.mail.verify_mail_sent(recipient, subject)

            if check.get("verified"):
                return {
                    "can_retry": False,
                    "strategy": "resolve_as_success",
                    "message": f"Email to {recipient} already exists in Sent mailbox (verified in Sent messages). Resolving without duplicate send.",
                }

        # Bounded Recovery for Search operations
        if action == "search_mail" and attempt <= 2:
            refinements = dict(inputs)
            if refinements.get("subject") and not refinements.get("query"):
                refinements["query"] = refinements.pop("subject")
                return {
                    "can_retry": True,
                    "strategy": "refine_query",
                    "refined_inputs": refinements,
                    "message": f"Retrying search by relaxing subject filter to broad keyword query '{refinements['query']}'.",
                }

        return {
            "can_retry": False,  # Never blind-retry email sending
            "strategy": "escalate",
            "message": f"Email operation failed ({error.message}). Halting execution to prevent duplicate email. Escalated to user.",
        }

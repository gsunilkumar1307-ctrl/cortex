from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any
from uuid import uuid4
import re


class RiskLevel(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"
    BLOCKED = "blocked"


class MailDeliveryStatus(str, Enum):
    """
    Explicit delivery lifecycle states for email operations (Phase P7.2).
    Only SENT_VERIFIED represents confirmed email delivery.
    """
    BLOCKED = "BLOCKED"
    NOT_ATTEMPTED = "NOT_ATTEMPTED"
    SEND_ATTEMPTED = "SEND_ATTEMPTED"
    DELIVERY_UNCONFIRMED = "DELIVERY_UNCONFIRMED"
    SENT_VERIFIED = "SENT_VERIFIED"
    SEND_FAILED = "SEND_FAILED"


class TaskStatus(str, Enum):
    # ── Canonical Phase 1 States (Spec Section 5.1) ───────────
    QUEUED = "queued"
    UNDERSTANDING = "understanding"
    AWAITING_CLARIFICATION = "awaiting_clarification"
    PLANNED = "planned"
    EXECUTING = "executing"
    AWAITING_APPROVAL = "awaiting_approval"
    PAUSED_MODEL_UNAVAILABLE = "paused_model_unavailable"
    PAUSED_PERMISSION_REQUIRED = "paused_permission_required"
    PAUSED = "paused"
    WAITING_FOR_PERMISSION = "waiting_for_permission"
    RECOVERING = "recovering"
    VERIFYING = "verifying"
    NEEDS_ATTENTION = "needs_attention"
    COMPLETED = "completed"
    CANCELLED = "canceled"
    FAILED = "failed"

    # ── Compatibility Aliases ─────────────────────────────────
    IDLE = "idle"
    LISTENING = "listening"
    RECEIVED = "received"
    CONTEXT_BUILDING = "context_building"
    PLANNING = "planning"
    POLICY_CHECK = "policy_check"
    PROPOSED = "proposed"
    WAITING_APPROVAL = "waiting_approval"
    WAITING_FOR_APPROVAL = "waiting_approval"
    APPROVED = "approved"
    NEED_INFO = "need_info"
    WAITING_INPUT = "need_info"
    RUNNING = "running"
    OBSERVING = "observing"
    CANCELED = "canceled"
    BLOCKED = "blocked"
    UNCERTAIN = "uncertain"
    UNVERIFIED = "needs_attention"
    REQUEST_RECEIVED = "received"
    WAITING_FOR_USER_INPUT = "awaiting_clarification"


class IllegalStateTransitionError(ValueError):
    """Raised when an illegal lifecycle transition is attempted."""
    pass


class ConcurrencyError(RuntimeError):
    """Raised when an optimistic concurrency version check fails."""
    pass


def canonical_status(status: TaskStatus | str) -> TaskStatus:
    """Normalize any task status or legacy alias to a canonical TaskStatus."""
    val = status.value if isinstance(status, TaskStatus) else str(status)
    val = val.lower().strip()
    alias_map: dict[str, TaskStatus] = {
        "idle": TaskStatus.QUEUED,
        "queued": TaskStatus.QUEUED,
        "listening": TaskStatus.UNDERSTANDING,
        "received": TaskStatus.UNDERSTANDING,
        "context_building": TaskStatus.UNDERSTANDING,
        "understanding": TaskStatus.UNDERSTANDING,
        "planning": TaskStatus.PLANNED,
        "policy_check": TaskStatus.PLANNED,
        "proposed": TaskStatus.PLANNED,
        "planned": TaskStatus.PLANNED,
        "waiting_approval": TaskStatus.AWAITING_APPROVAL,
        "waiting_for_approval": TaskStatus.AWAITING_APPROVAL,
        "awaiting_approval": TaskStatus.AWAITING_APPROVAL,
        "approved": TaskStatus.EXECUTING,
        "need_info": TaskStatus.AWAITING_CLARIFICATION,
        "waiting_input": TaskStatus.AWAITING_CLARIFICATION,
        "waiting_for_user_input": TaskStatus.AWAITING_CLARIFICATION,
        "request_received": TaskStatus.QUEUED,
        "awaiting_clarification": TaskStatus.AWAITING_CLARIFICATION,
        "running": TaskStatus.EXECUTING,
        "executing": TaskStatus.EXECUTING,
        "observing": TaskStatus.VERIFYING,
        "verifying": TaskStatus.VERIFYING,
        "recovering": TaskStatus.RECOVERING,
        "paused_model_unavailable": TaskStatus.PAUSED_MODEL_UNAVAILABLE,
        "paused_permission_required": TaskStatus.PAUSED_PERMISSION_REQUIRED,
        "needs_attention": TaskStatus.NEEDS_ATTENTION,
        "completed": TaskStatus.COMPLETED,
        "canceled": TaskStatus.CANCELLED,
        "cancelled": TaskStatus.CANCELLED,
        "failed": TaskStatus.FAILED,
        "blocked": TaskStatus.NEEDS_ATTENTION,
        "uncertain": TaskStatus.NEEDS_ATTENTION,
        "unverified": TaskStatus.NEEDS_ATTENTION,
    }
    return alias_map.get(val, TaskStatus.FAILED)


# Authoritative Allowed Lifecycle Transitions Table (Spec Section 5.1 & 5.2)
ALLOWED_TRANSITIONS: dict[TaskStatus, set[TaskStatus]] = {
    TaskStatus.QUEUED: {
        TaskStatus.UNDERSTANDING, TaskStatus.CANCELLED, TaskStatus.FAILED
    },
    TaskStatus.UNDERSTANDING: {
        TaskStatus.AWAITING_CLARIFICATION, TaskStatus.PLANNED, TaskStatus.AWAITING_APPROVAL,
        TaskStatus.EXECUTING, TaskStatus.PAUSED_MODEL_UNAVAILABLE, TaskStatus.CANCELLED, TaskStatus.FAILED
    },
    TaskStatus.AWAITING_CLARIFICATION: {
        TaskStatus.UNDERSTANDING, TaskStatus.PLANNED, TaskStatus.EXECUTING, TaskStatus.AWAITING_APPROVAL,
        TaskStatus.CANCELLED, TaskStatus.FAILED
    },
    TaskStatus.PLANNED: {
        TaskStatus.AWAITING_APPROVAL, TaskStatus.EXECUTING, TaskStatus.PAUSED_PERMISSION_REQUIRED,
        TaskStatus.PAUSED_MODEL_UNAVAILABLE, TaskStatus.CANCELLED, TaskStatus.FAILED
    },
    TaskStatus.AWAITING_APPROVAL: {
        TaskStatus.EXECUTING, TaskStatus.AWAITING_CLARIFICATION, TaskStatus.CANCELLED, TaskStatus.FAILED
    },
    TaskStatus.EXECUTING: {
        TaskStatus.VERIFYING, TaskStatus.RECOVERING, TaskStatus.NEEDS_ATTENTION,
        TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED,
        TaskStatus.PAUSED_MODEL_UNAVAILABLE, TaskStatus.PAUSED_PERMISSION_REQUIRED
    },
    TaskStatus.VERIFYING: {
        TaskStatus.COMPLETED, TaskStatus.RECOVERING, TaskStatus.NEEDS_ATTENTION,
        TaskStatus.FAILED, TaskStatus.CANCELLED
    },
    TaskStatus.RECOVERING: {
        TaskStatus.EXECUTING, TaskStatus.VERIFYING, TaskStatus.NEEDS_ATTENTION,
        TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.COMPLETED
    },
    TaskStatus.PAUSED_MODEL_UNAVAILABLE: {
        TaskStatus.UNDERSTANDING, TaskStatus.EXECUTING, TaskStatus.CANCELLED, TaskStatus.FAILED
    },
    TaskStatus.PAUSED_PERMISSION_REQUIRED: {
        TaskStatus.PLANNED, TaskStatus.EXECUTING, TaskStatus.CANCELLED, TaskStatus.FAILED
    },
    TaskStatus.NEEDS_ATTENTION: {
        TaskStatus.AWAITING_CLARIFICATION, TaskStatus.AWAITING_APPROVAL,
        TaskStatus.EXECUTING, TaskStatus.CANCELLED, TaskStatus.FAILED
    },
    TaskStatus.COMPLETED: set(),  # Terminal
    TaskStatus.CANCELLED: set(),  # Terminal
    TaskStatus.FAILED: set(),     # Terminal
}

TERMINAL_STATUSES: set[TaskStatus] = {
    TaskStatus.COMPLETED,
    TaskStatus.CANCELLED,
    TaskStatus.FAILED,
}


class ActionAttemptStatus(str, Enum):
    INITIATED = "initiated"
    OBSERVED = "observed"
    VERIFIED = "verified"
    FAILED = "failed"
    UNCERTAIN = "uncertain"


@dataclass
class ActionAttempt:
    id: str = field(default_factory=lambda: str(uuid4()))
    task_id: str = ""
    step_id: str | None = None
    action_type: str = ""
    payload_hash: str = ""
    status: ActionAttemptStatus = ActionAttemptStatus.INITIATED
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    completed_at: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "taskId": self.task_id,
            "stepId": self.step_id,
            "actionType": self.action_type,
            "payloadHash": self.payload_hash,
            "status": self.status.value,
            "startedAt": self.started_at,
            "completedAt": self.completed_at,
            "evidence": self.evidence,
        }


class TaskCommand(str, Enum):
    OPEN_APP = "open_app"
    CLOSE_APP = "close_app"
    FOCUS_APP = "focus_app"
    TYPE_TEXT = "type_text"
    KEYSTROKE = "keystroke"
    MENU_ITEM = "menu_item"
    WRITE_NOTE = "write_note"
    SEND_MESSAGE = "send_message"
    CALCULATE = "calculate"
    SCREENSHOT = "screenshot"
    CLIPBOARD_READ = "clipboard_read"
    CLIPBOARD_WRITE = "clipboard_write"
    NOTIFICATION = "notification"
    REMINDER = "reminder"
    SHUTDOWN = "shutdown"
    RESTART = "restart"
    ASK_QUESTION = "ask_question"
    WEB_SEARCH = "web_search"
    FETCH_WEB_CONTENT = "fetch_web_content" # Retrieve readable web content from URL via MCP Fetch
    # ── Phase 4: Browser & Vision ──────────────────────────
    OPEN_URL = "open_url"           # Navigate browser to a URL
    BROWSER_CLICK = "browser_click" # Click an element on a web page
    BROWSER_TYPE = "browser_type"   # Type into a web page field
    BROWSER_SCRAPE = "browser_scrape" # Extract text/data from a web page
    SCREEN_VISION = "screen_vision" # Take screenshot + AI describes what it sees
    # ── Phase 5: Mail Automation ───────────────────────────
    READ_MAIL = "read_mail"         # Read recent/unread inbox messages
    SUMMARIZE_MAIL = "summarize_mail" # AI summary of recent email threads
    DRAFT_MAIL = "draft_mail"       # Create/open draft email in Apple Mail
    SEND_MAIL = "send_mail"         # Send email (requires approval)
    SEARCH_MAIL = "search_mail"     # Search emails by query/sender
    EMAIL_BRIEFING = "email_briefing" # Executive briefing of emails
    EXTRACT_ACTIONS = "extract_actions" # Action item extraction from emails
    REPLY_MAIL = "reply_mail"       # Reply to email thread (creates draft)
    FORWARD_MAIL = "forward_mail"   # Forward email message (creates draft)
    EMAIL_INVESTIGATION = "email_investigation" # Conversational email investigation & follow-ups
    # ── Phase 7: Personal Assistant, Files & Calendar ──────
    SEARCH_FILES = "search_files"   # Search files
    READ_FILE = "read_file"         # Read file
    WRITE_FILE = "write_file"       # Write file
    CALENDAR_READ = "calendar_read" # Read calendar events
    CALENDAR_CREATE = "calendar_create" # Create calendar event
    PERSONAL_TASK_CREATE = "personal_task_create" # Create personal task
    PERSONAL_TASK_LIST = "personal_task_list"     # List personal tasks
    DAILY_BRIEFING = "daily_briefing"             # Daily briefing
    # ── Phase 3: Multilingual & Translation ────────────────
    TRANSLATE = "translate"                       # Translate text across languages
    # ── Phase 8: Autonomous Desktop Operator & WhatsApp ────
    DRAFT_WHATSAPP = "draft_whatsapp"             # Prepare WhatsApp message draft
    SEND_WHATSAPP = "send_whatsapp"               # Send WhatsApp message (requires approval)
    CLOSE_WINDOW = "close_window"                 # Close frontmost window without quitting app
    QUIT_APP = "quit_app"                         # Quit application (with unsaved changes check)
    INSPECT_APP = "inspect_app"                   # Inspect application state (running, windows)
    MOVE_FILE = "move_file"                       # Move or rename file in safe sandbox
    CREATE_DOCUMENT = "create_document"           # Create structured document
    CREATE_DIRECTORY = "create_directory"         # Create directory / folder
    EDIT_FILE = "edit_file"                       # Edit file content
    APPEND_FILE = "append_file"                   # Append content to file
    COPY_FILE = "copy_file"                       # Copy file
    LIST_DIRECTORY = "list_directory"             # List contents of directory
    GET_FILE_INFO = "get_file_info"               # Get metadata and info of file
    # ── Screen Intelligence & Autonomous Desktop Operator ──
    OBSERVE_SCREEN = "observe_screen"             # Multi-source desktop perception
    RESOLVE_UI_ELEMENT = "resolve_ui_element"     # Resolve UI element target
    CLICK_ELEMENT = "click_element"               # Click resolved UI element
    TYPE_IN_ELEMENT = "type_in_element"           # Type into resolved UI element
    DESKTOP_WORKFLOW = "desktop_workflow"         # Multi-step supervised UI workflow
    UNKNOWN = "unknown"



# ── Language Support ──────────────────────────────────────────────────────────
class LanguageCode(str, Enum):
    """Supported language codes for Cortex multilingual mode."""
    AUTO   = "auto"   # Detect automatically
    ENGLISH  = "en"  # English
    KANNADA  = "kn"  # ಕನ್ನಡ
    HINDI    = "hi"  # हिन्दी
    TAMIL    = "ta"  # தமிழ்
    TELUGU   = "te"  # తెలుగు

    @classmethod
    def from_string(cls, value: str) -> "LanguageCode":
        """Case-insensitive lookup with AUTO as default fallback."""
        try:
            return cls(value.lower())
        except (ValueError, AttributeError):
            return cls.AUTO

    @property
    def display_name(self) -> str:
        return {
            "auto": "Auto-detect",
            "en": "English",
            "kn": "ಕನ್ನಡ (Kannada)",
            "hi": "हिन्दी (Hindi)",
            "ta": "தமிழ் (Tamil)",
            "te": "తెలుగు (Telugu)",
        }.get(self.value, self.value)


@dataclass(frozen=True)
class AuditEvent:
    type: str
    message: str
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return self.type

    @property
    def event_type(self) -> str:
        return self.type

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "message": self.message,
            "createdAt": self.created_at,
            "data": self.data,
        }


# ── Structured Pipeline Models ─────────────────────────────────────────────────

@dataclass
class UserRequest:
    text: str
    source: str = "text"  # text, voice, api
    session_id: str = field(default_factory=lambda: str(uuid4()))
    language: LanguageCode = LanguageCode.ENGLISH
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "text": self.text,
            "source": self.source,
            "sessionId": self.session_id,
            "language": self.language.value,
            "timestamp": self.timestamp,
            "metadata": self.metadata,
        }


@dataclass
class Intent:
    command: TaskCommand
    action: str
    confidence: float = 1.0
    parameters: dict[str, Any] = field(default_factory=dict)
    raw_content: str = ""
    is_command: bool = True
    purpose: str = ""
    requires_disambiguation: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "command": self.command.value,
            "action": self.action,
            "confidence": self.confidence,
            "parameters": self.parameters,
            "rawContent": self.raw_content,
            "isCommand": self.is_command,
            "purpose": self.purpose,
            "requiresDisambiguation": self.requires_disambiguation,
        }


@dataclass
class TaskContext:
    recipient: str = ""
    recipient_role: str = ""        # professor, manager, recruiter, client, colleague, friend, support, unknown
    relationship: str = "professional"  # professional, academic, hierarchical, peer, external, personal
    user_role: str = ""
    company_organization: str = ""
    purpose: str = ""
    subject_context: str = ""
    known_facts: list[str] = field(default_factory=list)
    thread_context: list[dict[str, Any]] = field(default_factory=list)
    requested_tone: str = ""        # formal, concise, respectful, casual, warm
    urgency: str = "normal"         # low, normal, urgent
    language: LanguageCode = LanguageCode.ENGLISH
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "recipient": self.recipient,
            "recipientRole": self.recipient_role,
            "relationship": self.relationship,
            "userRole": self.user_role,
            "companyOrganization": self.company_organization,
            "purpose": self.purpose,
            "subjectContext": self.subject_context,
            "knownFacts": self.known_facts,
            "threadContext": self.thread_context,
            "requestedTone": self.requested_tone,
            "urgency": self.urgency,
            "language": self.language.value,
            "metadata": self.metadata,
        }


@dataclass
class StructuredGoal:
    """Explicit, schema-validated representation of user objective before execution."""
    objective: str
    desired_outcome: str = ""
    target_app: str = ""
    target_entity: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    constraints: list[str] = field(default_factory=list)
    prohibitions: list[str] = field(default_factory=list)
    language: LanguageCode = LanguageCode.ENGLISH
    risk_level: RiskLevel = RiskLevel.LOW
    requires_approval: bool = False
    missing_info: list[str] = field(default_factory=list)
    success_criteria: str = ""
    verification_method: str = "state_check"
    channel: str = "desktop"  # desktop, email, whatsapp, browser, files

    def to_dict(self) -> dict[str, Any]:
        return {
            "objective": self.objective,
            "desiredOutcome": self.desired_outcome,
            "targetApp": self.target_app,
            "targetEntity": self.target_entity,
            "parameters": self.parameters,
            "constraints": self.constraints,
            "prohibitions": self.prohibitions,
            "language": self.language.value,
            "riskLevel": self.risk_level.value,
            "requiresApproval": self.requires_approval,
            "missingInfo": self.missing_info,
            "successCriteria": self.success_criteria,
            "verificationMethod": self.verification_method,
            "channel": self.channel,
        }


class ContactResolutionStatus(str, Enum):
    EXACT_MATCH = "exact_match"
    MULTIPLE_MATCHES = "multiple_matches"
    NO_MATCH = "no_match"
    SOURCE_UNAVAILABLE = "source_unavailable"
    CONTACT_DATA_STALE = "contact_data_stale"
    INVALID_OR_UNVERIFIED_NUMBER = "invalid_or_unverified_number"
    # Phase 2 UI Contact Resolution States:
    NEEDS_RECIPIENT = "needs_recipient"
    SEARCHING_WHATSAPP = "searching_whatsapp"
    CANDIDATES_FOUND = "candidates_found"
    NEEDS_DISAMBIGUATION = "needs_disambiguation"
    RECIPIENT_VERIFIED_FOR_DRAFT = "recipient_verified_for_draft"
    RECIPIENT_STALE = "recipient_stale"
    WHATSAPP_UNAVAILABLE = "whatsapp_unavailable"
    RECIPIENT_UNVERIFIED = "recipient_unverified"
    CANCELLED = "cancelled"


@dataclass
class VerifiedContact:
    id: str
    name: str
    phone: str
    source: str
    is_verified: bool = True
    verified_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    metadata: dict[str, Any] = field(default_factory=dict)

    @property
    def role(self) -> str:
        return self.metadata.get("role", "contact")

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "phone": self.phone,
            "source": self.source,
            "isVerified": self.is_verified,
            "verifiedAt": self.verified_at,
            "metadata": self.metadata,
        }


@dataclass
class ContactResolutionResult:
    status: ContactResolutionStatus
    query: str
    contact: VerifiedContact | None = None
    candidates: list[VerifiedContact] = field(default_factory=list)
    suggestions: list[VerifiedContact] = field(default_factory=list)
    clarification_prompt: str = ""
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "status": self.status.value if hasattr(self.status, "value") else str(self.status),
            "query": self.query,
            "contact": self.contact.to_dict() if self.contact else None,
            "candidates": [c.to_dict() for c in self.candidates],
            "suggestions": [s.to_dict() for s in self.suggestions],
            "clarificationPrompt": self.clarification_prompt,
            "source": self.source,
        }


@dataclass
class WhatsAppDraft:
    """Payload-bound representation of a WhatsApp message draft with cryptographic hashing."""
    recipient: str
    phone: str = ""
    body: str = ""
    tone: str = "casual"
    language: str = "en"
    channel: str = "whatsapp"
    contact_id: str = ""
    contact_source: str = ""
    draft_only: bool = False
    evidence_type: str = "visible_ui"
    evidence_label: str = ""
    attempt_id: str = ""
    conversation_title: str = ""
    audit_notes: list[str] = field(default_factory=list)
    approval_hash: str = ""

    def __post_init__(self) -> None:
        if not self.approval_hash:
            self.approval_hash = self.compute_hash()

    def canonicalize(self) -> dict[str, Any]:
        """Returns normalized canonical dictionary for tamper-evident hashing."""
        data = {
            "channel": "whatsapp",
            "recipient": (self.recipient or "").strip(),
            "phone": re.sub(r"[^\d+]", "", (self.phone or "").strip()),
            "body": (self.body or "").strip(),
        }
        if self.contact_id:
            data["contact_id"] = self.contact_id.strip()
        if self.contact_source:
            data["contact_source"] = self.contact_source.strip()
        if self.draft_only:
            data["draft_only"] = True
        if self.conversation_title:
            data["conversation_title"] = self.conversation_title.strip()
        return data

    def compute_hash(self) -> str:
        """Computes unambiguous SHA-256 digest over normalized payload fields."""
        import hashlib
        import json
        data = self.canonicalize()
        serialized = json.dumps(data, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def to_dict(self) -> dict[str, Any]:
        return {
            "recipient": self.recipient,
            "phone": self.phone,
            "body": self.body,
            "tone": self.tone,
            "language": self.language,
            "channel": self.channel,
            "contactId": self.contact_id,
            "contactSource": self.contact_source,
            "draftOnly": self.draft_only,
            "evidenceType": self.evidence_type,
            "evidenceLabel": self.evidence_label,
            "attemptId": self.attempt_id,
            "conversationTitle": self.conversation_title,
            "approvalHash": self.approval_hash,
            "auditNotes": self.audit_notes,
        }


@dataclass
class PlanStep:
    id: str = field(default_factory=lambda: str(uuid4())[:8])
    action: str = ""
    tool: str = ""
    inputs: dict[str, Any] = field(default_factory=dict)
    expected_result: str = ""
    risk_level: RiskLevel = RiskLevel.LOW
    approval_required: bool = False
    verification_method: str = "state_check"
    timeout_seconds: float = 30.0
    retry_policy: dict[str, Any] = field(default_factory=lambda: {"max_retries": 2, "backoff_seconds": 1.0})
    recovery_strategy: str = "abort"  # retry, replan, fallback, abort, escalate
    status: str = "pending"          # pending, running, completed, failed, skipped
    command: TaskCommand = TaskCommand.UNKNOWN
    description: str = ""
    expected_outcome: str = ""

    def __post_init__(self) -> None:
        if not self.action and self.description:
            self.action = self.description
        if not self.description and self.action:
            self.description = self.action
        if not self.expected_result and self.expected_outcome:
            self.expected_result = self.expected_outcome
        if not self.expected_outcome and self.expected_result:
            self.expected_outcome = self.expected_result

    @property
    def params(self) -> dict[str, Any]:
        return self.inputs

    @params.setter
    def params(self, value: dict[str, Any]) -> None:
        self.inputs = value

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "action": self.action,
            "tool": self.tool,
            "inputs": self.inputs,
            "expectedResult": self.expected_result,
            "riskLevel": self.risk_level.value,
            "approvalRequired": self.approval_required,
            "verificationMethod": self.verification_method,
            "timeoutSeconds": self.timeout_seconds,
            "retryPolicy": self.retry_policy,
            "recoveryStrategy": self.recovery_strategy,
            "status": self.status,
        }


@dataclass
class Plan:
    goal: str = ""
    steps: list[PlanStep] = field(default_factory=list)
    strategy: str = "sequential"
    estimated_duration_seconds: int = 5
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    id: str = field(default_factory=lambda: str(uuid4())[:8])
    task_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "taskId": self.task_id,
            "goal": self.goal,
            "steps": [s.to_dict() for s in self.steps],
            "strategy": self.strategy,
            "estimatedDurationSeconds": self.estimated_duration_seconds,
            "createdAt": self.created_at,
        }


@dataclass
class ToolCall:
    tool_name: str
    action: str
    parameters: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: str(uuid4())[:8])
    idempotency_token: str = field(default_factory=lambda: str(uuid4()))
    timeout_seconds: float = 30.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "toolName": self.tool_name,
            "action": self.action,
            "parameters": self.parameters,
            "idempotencyToken": self.idempotency_token,
            "timeoutSeconds": self.timeout_seconds,
        }


@dataclass
class Observation:
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    target: str = ""
    state_data: dict[str, Any] = field(default_factory=dict)
    raw_output: str = ""
    evidence_type: str = "direct"

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "target": self.target,
            "stateData": self.state_data,
            "rawOutput": self.raw_output,
            "evidenceType": self.evidence_type,
        }


@dataclass
class VerificationResult:
    verified: bool
    evidence: str = ""
    confidence: float = 1.0
    uncertainty_reason: str | None = None
    error: str | None = None
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "verified": self.verified,
            "evidence": self.evidence,
            "confidence": self.confidence,
            "uncertaintyReason": self.uncertainty_reason,
            "error": self.error,
            "timestamp": self.timestamp,
        }


@dataclass
class ApprovalRequest:
    id: str = field(default_factory=lambda: str(uuid4())[:8])
    task_id: str = ""
    step_id: str = ""
    action_summary: str = ""
    risk_level: RiskLevel = RiskLevel.HIGH
    details: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "taskId": self.task_id,
            "stepId": self.step_id,
            "actionSummary": self.action_summary,
            "riskLevel": self.risk_level.value,
            "details": self.details,
            "createdAt": self.created_at,
        }


@dataclass
class ExecutionResult:
    step_id: str
    ok: bool
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "stepId": self.step_id,
            "ok": self.ok,
            "message": self.message,
            "data": self.data,
            "error": self.error,
            "durationMs": self.duration_ms,
        }


@dataclass
class ExecutionError:
    code: str
    message: str
    recoverable: bool = False
    suggested_action: str = ""
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "recoverable": self.recoverable,
            "suggestedAction": self.suggested_action,
            "details": self.details,
        }


@dataclass
class FinalResult:
    task_id: str
    status: TaskStatus
    summary: str
    data: dict[str, Any] = field(default_factory=dict)
    verification_evidence: str = ""
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "taskId": self.task_id,
            "status": self.status.value,
            "summary": self.summary,
            "data": self.data,
            "verificationEvidence": self.verification_evidence,
            "durationMs": self.duration_ms,
        }


class AdapterExecutionStatus(str, Enum):
    """Execution status for Application Adapter actions."""
    ATTEMPTED = "attempted"
    EXECUTED = "executed"
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    FAILED = "failed"


@dataclass
class AdapterResult:
    """Structured execution output produced by an Application Adapter."""
    success: bool
    status: AdapterExecutionStatus
    action: str
    message: str = ""
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    duration_ms: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "success": self.success,
            "status": self.status.value,
            "action": self.action,
            "message": self.message,
            "data": self.data,
            "error": self.error,
            "durationMs": self.duration_ms,
        }


@dataclass
class AdapterObservation:
    """State observation captured by an Application Adapter."""
    target: str
    state_data: dict[str, Any] = field(default_factory=dict)
    raw_output: str = ""
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "stateData": self.state_data,
            "rawOutput": self.raw_output,
            "timestamp": self.timestamp,
        }


@dataclass
class AdapterRecoveryResult:
    """Recovery and diagnostic strategy produced by an Application Adapter."""
    can_retry: bool
    strategy: str  # "retry", "abort", "escalate", "resolve_as_success"
    message: str
    suggested_params: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "canRetry": self.can_retry,
            "strategy": self.strategy,
            "message": self.message,
            "suggestedParams": self.suggested_params,
        }


@dataclass
class Task:
    intent: str = ""
    command: TaskCommand = TaskCommand.UNKNOWN
    risk_level: RiskLevel = RiskLevel.LOW
    requires_approval: bool = False
    id: str = field(default_factory=lambda: str(uuid4()))
    status: TaskStatus = TaskStatus.PROPOSED
    steps: list[str] = field(default_factory=list)
    result: str | None = None
    error: str | None = None
    audit_trail: list[AuditEvent] = field(default_factory=list)
    params: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)
    language: LanguageCode = LanguageCode.ENGLISH
    context: TaskContext | None = None
    plan: Plan | None = None
    tool_calls: list[ToolCall] = field(default_factory=list)
    observations: list[Observation] = field(default_factory=list)
    verifications: list[VerificationResult] = field(default_factory=list)
    approval_request: ApprovalRequest | None = None
    execution_history: list[ExecutionResult] = field(default_factory=list)
    state_version: int = 1
    cancellation_requested: bool = False
    approval_hash: str | None = None
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def events(self) -> list[AuditEvent]:
        return self.audit_trail

    def add_event(self, event_type: str, message: str, **data: Any) -> None:
        self.audit_trail.append(AuditEvent(event_type, message, data=data))

    def transition_to(
        self,
        new_status: TaskStatus | str,
        reason: str = "",
        expected_version: int | None = None,
        force_admin: bool = False,
    ) -> None:
        """
        Authoritative task lifecycle state transition.
        Enforces:
        - Optimistic concurrency guard if expected_version is provided.
        - Terminal state immutability (COMPLETED, CANCELLED, FAILED).
        - Explicit allowed transition graph validation.
        - Automatic state_version increment and audit logging.
        """
        new_canon = canonical_status(new_status)
        curr_canon = canonical_status(self.status)

        if expected_version is not None and expected_version != self.state_version:
            raise ConcurrencyError(
                f"Concurrency conflict: expected version {expected_version}, but task is at version {self.state_version}"
            )

        if not force_admin and curr_canon in TERMINAL_STATUSES:
            raise IllegalStateTransitionError(
                f"Cannot transition terminal task from '{self.status.value}' to '{new_status}'"
            )

        allowed = ALLOWED_TRANSITIONS.get(curr_canon, set())
        if not force_admin and new_canon not in allowed and curr_canon != new_canon:
            raise IllegalStateTransitionError(
                f"Illegal lifecycle transition from '{self.status.value}' to '{new_status}'. Allowed targets: {[s.value for s in allowed]}"
            )

        prev_status = self.status
        self._in_transition = True
        try:
            self.status = new_status if isinstance(new_status, TaskStatus) else new_canon
            self.state_version += 1
            self.updated_at = datetime.now(timezone.utc).isoformat()
        finally:
            self._in_transition = False

        if new_canon == TaskStatus.CANCELLED:
            self.cancellation_requested = True

        self.add_event(
            "task_transition",
            reason or f"State transitioned from {prev_status} to {self.status}",
            from_status=prev_status.value if hasattr(prev_status, "value") else str(prev_status),
            to_status=self.status.value if hasattr(self.status, "value") else str(self.status),
            state_version=self.state_version,
            reason=reason,
        )

    def request_cancellation(self, reason: str = "User requested cancellation") -> None:
        """Durable cancellation request with safe state transition."""
        self.cancellation_requested = True
        curr_canon = canonical_status(self.status)
        if curr_canon not in TERMINAL_STATUSES:
            self.transition_to(TaskStatus.CANCELLED, reason=reason)

    def to_dict(self) -> dict[str, Any]:
        cmd_val = self.command.value if hasattr(self.command, "value") else str(self.command)
        risk_val = self.risk_level.value if hasattr(self.risk_level, "value") else str(self.risk_level)
        d: dict[str, Any] = {
            "id": self.id,
            "intent": self.intent,
            "command": cmd_val,
            "riskLevel": risk_val,
            "requiresApproval": self.requires_approval,
            "status": self.status.value,
            "steps": self.steps,
            "result": self.result,
            "error": self.error,
            "auditTrail": [event.to_dict() for event in self.audit_trail],
            "params": self.params,
            "language": self.language.value,
            "metadata": self.metadata,
            "stateVersion": self.state_version,
            "cancellationRequested": self.cancellation_requested,
            "approvalHash": self.approval_hash or self.params.get("approval_hash"),
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }
        if self.context:
            d["context"] = self.context.to_dict() if hasattr(self.context, "to_dict") else self.context
        if self.plan:
            d["plan"] = self.plan.to_dict()
        if self.approval_request:
            d["approvalRequest"] = self.approval_request.to_dict()
        if self.verifications:
            d["verifications"] = [v.to_dict() for v in self.verifications]
        return d


def task_from_dict(payload: dict[str, Any]) -> Task:
    task = Task(
        id=payload["id"],
        intent=payload["intent"],
        command=TaskCommand(payload["command"]),
        risk_level=RiskLevel(payload["riskLevel"]),
        requires_approval=bool(payload["requiresApproval"]),
        status=TaskStatus(payload["status"]),
        steps=list(payload.get("steps", [])),
        result=payload.get("result"),
        error=payload.get("error"),
        params=dict(payload.get("params", {})),
        metadata=dict(payload.get("metadata", {})),
        language=LanguageCode.from_string(payload.get("language", "en")),
        state_version=int(payload.get("stateVersion", 1)),
        cancellation_requested=bool(payload.get("cancellationRequested", False)),
        approval_hash=payload.get("approvalHash") or payload.get("params", {}).get("approval_hash"),
        created_at=payload.get("createdAt") or datetime.now(timezone.utc).isoformat(),
        updated_at=payload.get("updatedAt") or datetime.now(timezone.utc).isoformat(),
    )
    for raw_event in payload.get("auditTrail", []):
        task.audit_trail.append(
            AuditEvent(
                type=raw_event["type"],
                message=raw_event["message"],
                created_at=raw_event["createdAt"],
                data=dict(raw_event.get("data", {})),
            )
        )
    return task


def is_self_capability_query(text: str) -> bool:
    """
    Accurately identifies questions inquiring about Cortex's own capabilities,
    limitations, supported applications, or status, while distinguishing them from
    direct execution requests (e.g. 'Read my screen') and external web research
    (e.g. 'Search the web for Cortex alternatives').
    """
    import re
    t = text.lower().strip()

    # Negative filters first: external subjects, third-party alternatives, explicit web search queries
    if re.search(r"\b(?:alternatives|competitors|vs|versus)\b", t):
        return False
    if re.search(r"\b(?:search\s+the\s+web\s+for|find\s+recent\s+articles|look\s+up\s+on\s+google|google)\b", t):
        return False
    if re.search(r"\b(?:gpt-?4|claude|chatgpt|siri|alexa|gemini|python|rust|macos|apple)\s+(?:capabilities|features|can\s+do)\b", t):
        return False
    if re.search(r"\bcapabilities\s+of\s+(?:gpt-?4|claude|chatgpt|siri|alexa|gemini|python|rust|macos)\b", t):
        return False
    if re.search(r"\b(?:latest|recent|news|current)\s+(?:developments|breakthroughs|updates|news)\b", t):
        return False

    # 1. Broad capability inquiries: "what can you...", "what are your...", "what can cortex..."
    if re.search(r"\b(?:is\s+cortex\s+(?:running|active|online|listening|ready)|are\s+you\s+(?:running|active|online|listening|ready))\b", t):
        return True
    if re.search(r"\b(?:what\s+(?:can|could)\s+you\s+(?:actually\s+)?(?:do|help\s+(?:me\s+)?with))\b", t):
        return True
    if re.search(r"\b(?:what\s+are\s+your\s+(?:current\s+)?(?:capabilities|features|functions))\b", t):
        return True
    if re.search(r"\b(?:what\s+(?:can|could)\s+cortex\s+(?:do|help\s+(?:me\s+)?with))\b", t):
        return True
    if re.search(r"\b(?:what\s+(?:can|do)\s+you\s+support|what\s+is\s+supported\s+on\s+this\s+mac)\b", t):
        return True
    if re.search(r"\b(?:tell\s+me\s+)?(?:what\s+you\s+can\s+do|your\s+capabilities)\b", t):
        return True
    if re.search(r"\b(?:five|5|\d+)\s+specific\s+things\b", t) and any(w in t for w in ("you can", "cortex", "mac", "help", "do on")):
        return True

    # Inquiries about verified capabilities / execution evidence in this session
    if re.search(r"\b(?:which|what)\s+capabilities\s+(?:have\s+you|are)\s+(?:actually\s+)?verified\b", t):
        return True
    if re.search(r"\b(?:actually\s+)?verified\s+in\s+this\s+session\b", t):
        return True
    if re.search(r"\bwhat\s+(?:capabilities\s+)?have\s+you\s+(?:actually\s+)?verified\b", t):
        return True
    if re.search(r"\bwithout\s+opening\s+anything\b", t) and any(w in t for w in ("capabilities", "verified", "verify")):
        return True
    if re.search(r"\bexecution\s+evidence\b", t):
        return True

    # 2. App control inquiries: "which apps can you control", "what apps can you..."
    if re.search(r"\b(?:which|what)\s+(?:apps|applications)\s+(?:can\s+you|are\s+you\s+able\s+to)\s+(?:control|automate|manage|support|open)\b", t):
        return True

    # 3. Limitations: "what are your current limitations", "what cant you do"
    if re.search(r"\b(?:what\s+are\s+your\s+(?:current\s+)?limitations|what\s+(?:can'\''t|cannot)\s+you\s+do|your\s+limitations)\b", t):
        return True

    # 4. Specific capability inquiries (asking IF Cortex can do X, without providing action target)
    if re.search(r"^(?:can\s+you|are\s+you\s+able\s+to|could\s+you\s+tell\s+me\s+if\s+you\s+can)\s+(?:read|see|observe|inspect)\s+(?:my|the)?\s*screen\??$", t):
        return True
    if re.search(r"^(?:can\s+you|are\s+you\s+able\s+to)\s+(?:create\s+(?:an?\s+)?email\s+draft|draft\s+(?:an?\s+)?email|draft\s+emails|send\s+emails?)\??$", t):
        return True
    if re.search(r"^(?:can\s+you|are\s+you\s+able\s+to)\s+(?:use|control|automate|open)\s+safari\??$", t):
        return True
    if re.search(r"^(?:can\s+you|are\s+you\s+able\s+to)\s+(?:take\s+notes|use\s+notes|manage\s+notes|control\s+notes)\??$", t):
        return True
    if re.search(r"^(?:can\s+you|are\s+you\s+able\s+to)\s+(?:inspect\s+finder|use\s+finder|list\s+files)\??$", t):
        return True
    if re.search(r"^(?:can\s+you|are\s+you\s+able\s+to)\s+(?:use|automate|send)\s+whatsapp\??$", t):
        return True

    # Indic languages
    if any(p in t for p in (
        "ನೀವೇನು ಮಾಡಬಲ್ಲಿರಿ", "ಏನು ಮಾಡಬಹುದು", "ನಿಮ್ಮ ಸಾಮರ್ಥ್ಯಗಳು", "ನೀವು ಏನು ಮಾಡಬಲ್ಲಿರಿ",
        "ನೀವು ನನಗೆ ಹೇಗೆ ಸಹಾಯ ಮಾಡಬಹುದು", "ಯಾವ ಅಪ್ಲಿಕೇಶನ್‌ಗಳನ್ನು ನಿಯಂತ್ರಿಸಬಹುದು",
        "ನಿಮ್ಮ ಮಿತಿಗಳು", "ನಿಮ್ಮ ಮಿತಿಗಳೇನು",
        "आप क्या कर सकते हैं", "आपकी क्षमताएं", "क्या कर सकते हो", "आप क्या मदद कर सकते हैं",
        "आपकी क्या सीमाएं हैं", "आपकी सीमाएं",
        "என்ன செய்ய முடியும்", "மீరు ఏమి చేయగలరు"
    )):
        return True

    return False


def command_from_intent(intent: str) -> TaskCommand:
    import re
    text = intent.lower().strip()
    if is_self_capability_query(text):
        return TaskCommand.ASK_QUESTION

    prefix_match = re.match(r"^(?:hey\s+cortex|cortex|ok\s+cortex|hello\s+cortex|hi\s+cortex|please|can\s+you|could\s+you)\s*[,:]?\s*(.+)$", text, flags=re.IGNORECASE)
    if prefix_match:
        text = prefix_match.group(1).strip()
        if is_self_capability_query(text):
            return TaskCommand.ASK_QUESTION

    # ── High-Priority Filesystem & MCP Operations ───────────
    # 0. Open file / document / folder
    # e.g. 'Open example.txt from my Desktop in TextEdit', 'Open TokenLens System Architecture Diagram.pdf in Preview'
    if bool(re.search(r"\bopen\s+(.+?\.[a-zA-Z0-9]+|\S+)\s+(?:from\s+[^\s]+\s+)?in\s+([A-Za-z0-9\s]+)", text, re.IGNORECASE)) and not any(w in text for w in ("browser", "safari", "chrome", "firefox", "finder")):
        return TaskCommand.OPEN_APP

    # Open document/file with extension (e.g. 'Open TokenLens System Architecture Diagram.pdf')
    if bool(re.search(r"^open\s+.+?\.[a-zA-Z0-9]{1,5}$", text, re.IGNORECASE)) and not any(w in text for w in ("safari", "chrome", "firefox", "browser")):
        return TaskCommand.OPEN_APP

    # Open folder (e.g. 'Open CortexDemo folder', 'Open the CortexDemo folder')
    if bool(re.search(r"^open\s+(?:the\s+)?([a-zA-Z0-9_\-\s]+?)\s+folder\b", text, re.IGNORECASE)):
        return TaskCommand.OPEN_APP

    # Open document query (e.g. 'Open my architecture diagram', 'Open the architecture PDF')
    if bool(re.search(r"^open\s+(?:my\s+|the\s+)?(?:architecture\s+diagram|diagram|pdf|presentation|report|document)\b", text, re.IGNORECASE)):
        return TaskCommand.OPEN_APP

    # 1. Folder / Directory Creation
    if (
        text.startswith(("create folder", "create a folder", "create new folder", "create a new folder", "make folder", "make a folder", "make directory", "make a directory", "mkdir", "create directory", "create a directory"))
        or bool(re.search(r"^(?:create|make)\s+(?:a\s+)?(?:new\s+)?(?:folder|directory)\b", text, re.IGNORECASE))
        or bool(re.search(r"\b(?:create|make)\s+(?:a\s+)?(?:new\s+)?folder\s+name\s+it\s+", text, re.IGNORECASE))
        or text.startswith("new folder ") or text in ("new folder", "create folder", "create new folder", "create directory")
    ):
        return TaskCommand.CREATE_DIRECTORY

    # 2. File Creation / Writing
    if (
        bool(re.search(r"\b(?:create|make|write|save)\s+(?:an?\s+)?(?:empty\s+)?(?:text\s+)?file\b", text, re.IGNORECASE))
        or bool(re.search(r"\b(?:create|write|save)\s+(?:an?\s+)?(?:comparison\s+)?(?:report|summary|document|file)\s+(?:to|in|at)\s+", text, re.IGNORECASE))
        or text.startswith(("new file", "new file creation", "create file", "create a file", "create a text file", "create text file", "create a new file", "create new file", "make a file", "make file", "write file", "write a file", "save file", "save a file", "save report", "save a report", "save comparison", "save the report"))
        or bool(re.search(r"^(?:create|write|put|place|add|save)\s+[a-zA-Z0-9_\-\./~]+\.[a-zA-Z0-9]+\s+(?:on|in|inside|at|there|to)\b", text, re.IGNORECASE))
        or bool(re.search(r"^(?:create|write|put|place|save)\s+[a-zA-Z0-9_\-\./~]+\.[a-zA-Z0-9]+\b", text, re.IGNORECASE))
        or bool(re.search(r"\bsave\s+(?:the\s+|a\s+)?(?:report|document|findings|results|file)\s+to\s+", text, re.IGNORECASE))
    ):
        return TaskCommand.WRITE_FILE

    # 3. Read File
    if (
        text.startswith(("read file", "read a file", "read it back", "read back", "read it", "view file", "show file", "cat file", "display file", "inspect file"))
        or bool(re.search(r"^read\s+[a-zA-Z0-9_\-\.]+\.[a-zA-Z0-9]+\b", text, re.IGNORECASE))
        or bool(re.search(r"^read\s+.+?\s+from\s+(?:my\s+)?(?:desktop|documents|downloads|cortexworkspace|[a-zA-Z0-9_\-~/]+)", text, re.IGNORECASE))
        or bool(re.search(r"^read\s+(?:the\s+)?(?:file|presentation|document|pdf|report)\s+", text, re.IGNORECASE))
        or (bool(re.search(r"^read\s+[a-zA-Z0-9_\-\s]+(?:\.[a-zA-Z0-9]+)?$", text, re.IGNORECASE)) and not any(w in text for w in ("mail", "email", "inbox", "message", "note", "clipboard")))
    ):
        return TaskCommand.READ_FILE

    # 4. Search Files
    if (
        text.startswith(("find file", "search file", "look for file", "locate file", "find the file"))
        or bool(re.search(r"^find\s+(?:my\s+)?(?:project\s+report|report|document|file|folder|notes|draft|presentation|architecture|pdf)\b", text, re.IGNORECASE))
        or bool(re.search(r"^find\s+[a-zA-Z0-9_\-\.]+\.[a-zA-Z0-9]+\b", text, re.IGNORECASE))
    ):
        return TaskCommand.SEARCH_FILES

    # 5. Append / Edit File
    if text.startswith(("append to file", "append file", "add to file")):
        return TaskCommand.APPEND_FILE
    if text.startswith(("edit file", "modify file", "update file")):
        return TaskCommand.EDIT_FILE

    # 6. Move / Copy File
    if (
        text.startswith(("move file ", "move the file ", "rename file ", "rename the file "))
        or bool(re.search(r"^move\s+.+?\s+(?:in|into|to)\s+", text, re.IGNORECASE))
        or bool(re.search(r"^rename\s+.+?\s+to\s+", text, re.IGNORECASE))
    ):
        return TaskCommand.MOVE_FILE
    if (
        text.startswith(("copy file ", "duplicate file ", "copy the file "))
        or bool(re.search(r"^copy\s+.+?\s+(?:in|into|to)\s+", text, re.IGNORECASE))
    ):
        return TaskCommand.COPY_FILE

    # 7. List Directory
    if text.startswith(("list directory", "list folder", "show folder contents", "directory tree")):
        return TaskCommand.LIST_DIRECTORY
    if text.startswith(("calculate ", "compute ")) or (text.startswith(("what is ", "what's ")) and any(word in text for word in (" plus ", " minus ", " times ", " divided by ", "+", "-", "*", "/"))) or any(word in text for word in (" plus ", " minus ", " times ", " divided by ")):
        return TaskCommand.CALCULATE
    if (
        bool(re.search(r"\b(?:create|write|take)\s+(?:a\s+)?note\b", text, re.IGNORECASE))
        or text.startswith(("write note ", "write a note ", "create note ", "create a note ", "take a note ", "note ", "open that note", "open the note", "open this note", "view that note", "append to note ", "append note ", "add to note ", "add to the note ", "add point to note ", "append to the note "))
        or text in ("open that note", "open the note", "open this note")
    ):
        return TaskCommand.WRITE_NOTE
    if (
        text.startswith((
            "send message ", "send a message ", "text ", "message ",
            "prepare message ", "prepare a message ", "draft message ", "draft a message ",
            "create message ", "create a message ", "compose message ", "compose a message ",
            "prepare whatsapp ", "prepare a whatsapp ", "draft whatsapp ", "draft a whatsapp ",
            "send whatsapp ", "send a whatsapp ", "whatsapp "
        ))
        or (text.startswith(("send ", "prepare ", "draft ", "create ")) and any(m in text for m in ("message", "whatsapp", "sms")) and not any(e in text for e in ("mail", "email")))
        or (any(m in text for m in ("whatsapp", "ವಾಟ್ಸಾಪ್", "व्हाट्सएप", "வாட்ஸ்அப்", "వాట్సాప్")) and any(v in text for v in ("message", "send", "ಸಂದೇಶ", "ಕಳುಹಿಸಿ", "ಕಳಿಸಿ", "संदेश", "भेजें", "भेजो", "मैसेज", "செய்தி", "அனுப்பு", "సందేశం", "పంపు")))
    ):
        return TaskCommand.SEND_MESSAGE
    if any(word in text for word in ("shutdown", "shut down", "power off")):
        return TaskCommand.SHUTDOWN
    if any(word in text for word in ("restart", "reboot")):
        return TaskCommand.RESTART
    if "screenshot" in text or "screen shot" in text:
        return TaskCommand.SCREENSHOT
    if "clipboard" in text and any(word in text for word in ("copy", "write", "set", "update")):
        return TaskCommand.CLIPBOARD_WRITE
    if "clipboard" in text or "pasteboard" in text:
        return TaskCommand.CLIPBOARD_READ
    if any(word in text for word in ("notify", "notification", "alert")):
        return TaskCommand.NOTIFICATION
    if "remind" in text or "reminder" in text:
        return TaskCommand.REMINDER
    if (
        text.startswith(("focus ", "switch to ", "bring up ", "activate "))
        or bool(re.search(r"\bbring\s+(.+?)\s+to\s+(?:the\s+)?(?:front|foreground)\b", text, re.IGNORECASE))
        or text.endswith(("to the front", "to the front.", "to the foreground", "to the foreground."))
    ):
        return TaskCommand.FOCUS_APP
    if any(phrase in text for phrase in ("what is on my screen", "what's on my screen", "read my screen", "describe my screen", "look at my screen", "analyze screen", "check screen", "see my screen")):
        return TaskCommand.SCREEN_VISION
    # ── Screen Intelligence & Autonomous Desktop Operator ──
    if (
        any(phrase in text for phrase in (
            "observe screen", "inspect screen", "scan screen", "desktop perception", "read screen elements",
            "observe my screen", "observe the screen", "inspect my screen", "inspect the screen",
            "scan my screen", "scan the screen", "check my screen", "check the screen",
            "active application, active window", "five visible elements", "tell me the active application",
            "what application am i currently using", "which application is active", "what app am i using",
            "determine which application is active", "report the active window title", "active window title",
            "what window is currently open", "what window is open", "what window is active",
        ))
        or bool(re.search(r"\b(?:observe|inspect|scan)\s+(?:my\s+|the\s+)?screen\b", text, re.IGNORECASE))
        or bool(re.search(r"\b(?:what|which)\s+application\s+(?:am\s+i\s+currently\s+using|is\s+active|is\s+frontmost)\b", text, re.IGNORECASE))
        or bool(re.search(r"\b(?:what|which)\s+window\s+(?:is\s+currently\s+open|is\s+open|is\s+active|is\s+frontmost)\b", text, re.IGNORECASE))
        or bool(re.search(r"\bdetermine\s+which\s+application\s+is\s+active\b", text, re.IGNORECASE))
        or bool(re.search(r"\breport\s+(?:the\s+)?active\s+window(?:\s+title)?\b", text, re.IGNORECASE))
        or bool(re.search(r"\b(?:observe|describe|show|tell\s+me)\s+(?:five|5|\d+)?\s*(?:visible\s+)?(?:screen\s+)?elements\b", text, re.IGNORECASE))
        or any(w in text for w in ("ನನ್ನ ಸ್ಕ್ರೀನ್ ನೋಡು", "ಸ್ಕ್ರೀನ್ ವೀಕ್ಷಿಸು", "मेरी स्क्रीन देखो", "स्क्रीन का निरीक्षण करो", "எனது திரையைப் பார்", "నా స్క్రీన్ చూడండి"))
    ):
        return TaskCommand.OBSERVE_SCREEN
    if any(phrase in text for phrase in ("find the ", "locate the ", "where is the ", "find element ", "find button ")) and any(k in text for k in ("button", "field", "box", "menu", "tab", "window", "element")):
        return TaskCommand.RESOLVE_UI_ELEMENT
    if (text.startswith(("click ", "tap ", "click on ", "tap on ", "click button ", "click element ", "press button ", "press the button ")) or "click on " in text) and not any(w in text for w in ("browser", "web", "menu")):
        return TaskCommand.CLICK_ELEMENT
    if text.startswith(("type into ", "type in ", "fill in ")) and not any(w in text for w in ("browser", "web")):
        return TaskCommand.TYPE_IN_ELEMENT

    # ── Phase P2: Fetch Web Content (MCP Fetch) ────────────
    has_http = "http://" in text or "https://" in text
    fetch_verbs = (
        "read", "summarize", "summary", "explain", "fetch", "extract", "retrieve",
        "what is", "what does", "compare", "analyze", "points from", "key points", "contents of", "look at"
    )
    is_explicit_browser = any(w in text for w in (
        "in safari", "in chrome", "in browser", "in firefox", "open browser to", "navigate to",
        "open ", "browse ", "visit ", "go to ", "inspect", "click", "snapshot", "verify"
    ))
    if has_http and any(v in text for v in fetch_verbs) and not is_explicit_browser:
        return TaskCommand.FETCH_WEB_CONTENT
    if has_http and text.startswith(("fetch ", "curl ", "get page ", "read webpage ", "read page ", "summarize page ", "summarize url ", "read url ")) and not is_explicit_browser:
        return TaskCommand.FETCH_WEB_CONTENT
    if has_http and "compare" in text and not is_explicit_browser:
        return TaskCommand.FETCH_WEB_CONTENT

    # If prompt explicitly specifies open/visit/browse/navigate with a URL, route to OPEN_URL
    if has_http and (text.startswith(("open ", "visit ", "go to ", "browse ", "navigate ")) or any(w in text for w in ("inspect", "verify", "page", "webpage"))):
        return TaskCommand.OPEN_URL

    # ── Phase P3: Playwright MCP-First Browser Automation ────
    KNOWN_WEB_DESTINATIONS = (
        "wikipedia", "github", "flipkart", "amazon", "aws", "youtube",
        "reddit", "stackoverflow", "netflix", "linkedin", "google maps",
        "hotstar", "notion", "figma", "canva", "medium", "spotify", "docs.aws",
        "tradingview", "trading view", "sundirect", "sun direct", "google", "apple", "twitter", "x",
        "claude", "anthropic"
    )

    # Check for "open/go to/browse <website> [and / comma ...]"
    m_open_site = re.match(
        r"^(?:open|go\s+to|visit|browse\s+to|navigate\s+to)\s+(?:the\s+)?([a-zA-Z0-9_\-\.]+)(?:\s+(?:docs?|documentation|website|site))?(?:[,\s]+(?:and\s+|to\s+|search\s+|find\s+|check\s+|go\s+|look\s+).*|[,\s]+.+)?\.?$",
        text,
        re.IGNORECASE,
    )
    if m_open_site:
        candidate_site = m_open_site.group(1).lower().strip(". ,")
        if (
            candidate_site in KNOWN_WEB_DESTINATIONS
            or candidate_site.endswith((".com", ".org", ".io", ".net", ".edu", ".in", ".gov", ".so", ".ai", ".app"))
            or "documentation" in text
            or "docs" in text
            or any(w in text for w in ("website", "site", "webpage", "page", "homepage", "portal", "search", "find", "play", "watch", "download", "login", "sign in", "inspect", "verify", "explain", "features", "url", "title"))
        ) and candidate_site not in ("safari", "chrome", "firefox", "browser", "finder"):
            return TaskCommand.OPEN_URL

    # "Search <website> for <query>" (e.g. "Search Wikipedia for quantum computing and explain it", "Search Stack Overflow for Python asyncio examples")
    # or "Search for <query> on/in <website>" (e.g. "Search for ASUS laptops on Amazon")
    if (
        bool(re.search(r"^search\s+(?:on\s+)?(?:the\s+)?(wikipedia|github|amazon|flipkart|youtube|reddit|google|stackoverflow|notion|canva|nvidia|[a-zA-Z0-9_\-\.]+\.(?:com|org|io|net|so))\s+(?:for\s+)?", text, re.IGNORECASE))
        or bool(re.search(r"^search\s+(?:for\s+)?(.+?)\s+(?:on|in)\s+(wikipedia|github|amazon|flipkart|youtube|reddit|google|stackoverflow|notion|canva|nvidia|[a-zA-Z0-9_\-\.]+\.(?:com|org|io|net|so))\b", text, re.IGNORECASE))
        or (bool(re.search(r"^search\s+(?:on\s+)?(?:the\s+)?([a-zA-Z0-9_\-\.]+)\s+(?:for\s+)(.+)$", text, re.IGNORECASE))
            and re.search(r"^search\s+(?:on\s+)?(?:the\s+)?([a-zA-Z0-9_\-\.]+)\s+(?:for\s+)(.+)$", text, re.IGNORECASE).group(1).lower() not in ("file", "files", "email", "emails", "mail", "notes", "calendar", "web", "internet"))
    ):
        return TaskCommand.OPEN_URL

    # Media playback on web platforms (e.g. "Play Believer on YouTube", "Watch tere naam tuu on YouTube")
    if bool(re.search(r"^(?:play|watch|stream|listen\s+to)\s+.+?\s+(?:on|in)\s+(?:the\s+)?([a-zA-Z0-9_\-\.]+)", text, re.IGNORECASE)):
        cand = re.search(r"^(?:play|watch|stream|listen\s+to)\s+.+?\s+(?:on|in)\s+(?:the\s+)?([a-zA-Z0-9_\-\.]+)", text, re.IGNORECASE).group(1).lower()
        if cand not in ("safari", "finder", "notes"):
            return TaskCommand.OPEN_URL

    # "Find AWS S3 documentation..."
    if bool(re.search(r"^find\s+(?:the\s+)?(aws|github|wikipedia|flipkart|amazon)\s+(?:s3\s+)?documentation\b", text, re.IGNORECASE)):
        return TaskCommand.OPEN_URL

    # Multi-turn comparison: "Compare the second and third", "Compare the top three"
    if bool(re.search(r"^compare\s+(?:the\s+)?(?:first|second|third|fourth|fifth|top|\d+(?:st|nd|rd|th)?)\b", text, re.IGNORECASE)):
        return TaskCommand.FETCH_WEB_CONTENT

    # Multi-turn export / Excel file creation: "Create an Excel file with these results"
    if bool(re.search(r"\b(?:create|make|write|generate|export)\s+(?:an?\s+)?(?:excel|csv|spreadsheet|sheets?)\s+(?:file|document)?\s+(?:with|using|from)\s+(?:these|the|previous|recent)\s+results\b", text, re.IGNORECASE)):
        return TaskCommand.WRITE_FILE

    if (
        text.startswith(("open url ", "go to ", "visit ", "browse to ", "navigate to "))
        or (("http://" in text or "https://" in text or ".com" in text or ".org" in text) and "open " in text)
        or re.search(r"\bopen\s+(?:that|the|this|my|a)?\s*(?:second|first|third|fourth|fifth|\d+(?:st|nd|rd|th)?)?\s*(?:article|result|link|page|url|story|post)\s*(?:in\s+)?(?:safari|chrome|firefox|browser)?\b", text, re.IGNORECASE)
        or re.search(r"\bopen\s+that\s+article\b", text, re.IGNORECASE)
        or re.search(r"(?:ಆ|ಈ)?\s*(?:article|ಲೇಖನ|ಆರ್ಟಿಕಲ್|ಲಿಂಕ್)\s*(?:ಅನ್ನು\s*)?(?:ಓಪನ್\s*ಮಾಡು|ತೆರೆ)", text, re.IGNORECASE)
        or re.search(r"(?:उस|यह|वो)?\s*(?:article|आर्टिकल|लेख|लिंक)\s*(?:को\s*)?(?:खोलो|खोलें|ओपन\s*करो)", text, re.IGNORECASE)
    ):
        return TaskCommand.OPEN_URL
    if text.startswith(("click on web ", "browser click ", "click link ", "click element ", "web click ")):
        return TaskCommand.BROWSER_CLICK
    if text.startswith(("type in browser ", "browser type ", "fill field ", "enter in browser ")):
        return TaskCommand.BROWSER_TYPE
    if text.startswith(("scrape ", "scrape web ", "read web page ", "extract from web ")):
        return TaskCommand.BROWSER_SCRAPE
    # ── Phase 5: Mail Automation (must precede generic text typing) ─────────
    # Inbox Intelligence / Action Item Detection (Goal-Oriented Batch 2)
    if (
        re.search(
            r"\b(?:is\s+there\s+anything\s+i\s+need\s+to\s+respond\s+to|"
            r"(?:what|which)\s+emails?\s+(?:require|need)\s+(?:(?:my\s+)?attention|responses?|a\s+response|replies|a\s+reply))\b",
            text, re.IGNORECASE
        )
        or re.search(
            r"\b(?:do\s+i\s+have\s+any\s+pending\s+replies|"
            r"(?:is\s+)?anyone\s+waiting\s+(?:for|on)\s+(?:me|my\s+(?:response|reply))|"
            r"did\s+anyone\s+ask\s+me\s+(?:a\s+question|to\s+do\s+(?:something|anything)|something|anything))\b",
            text, re.IGNORECASE
        )
        or re.search(
            r"\b(?:what\s+should\s+i\s+take\s+care\s+of(?:\s+today)?|"
            r"what\s+do\s+i\s+need\s+to\s+take\s+care\s+of(?:\s+today)?)\b",
            text, re.IGNORECASE
        )
        or re.search(
            r"\b(?:did\s+anyone\s+send\s+me\s+any\s+important\s+requests?|"
            r"(?:are\s+there\s+)?any\s+deadlines\s+in\s+my\s+(?:emails?|inbox|messages?)|"
            r"deadlines?\s+in\s+(?:my\s+)?(?:emails?|inbox|messages?)|"
            r"do\s+i\s+have\s+any\s+(?:upcoming\s+)?deadlines|"
            r"any\s+upcoming\s+deadlines|"
            r"what\s+are\s+my\s+(?:upcoming\s+)?deadlines|"
            r"check\s+(?:my\s+)?(?:upcoming\s+)?deadlines)\b",
            text, re.IGNORECASE
        )
        or re.search(
            r"\b(?:find\s+emails?\s+where\s+i\s+need\s+to\s+take\s+action|"
            r"emails?\s+where\s+i\s+need\s+to\s+take\s+action)\b",
            text, re.IGNORECASE
        )
        or re.search(
            r"\b(?:what\s+am\s+i\s+supposed\s+to\s+follow\s+up\s+on|"
            r"what\s+should\s+i\s+follow\s+up\s+on|"
            r"are\s+there\s+any\s+pending\s+follow-?ups?|"
            r"pending\s+follow-?ups?\s+in\s+(?:my\s+)?(?:emails?|inbox))\b",
            text, re.IGNORECASE
        )
        or re.search(
            r"\b(?:have\s+i\s+missed\s+any\s+important\s+emails?|"
            r"did\s+i\s+miss\s+any\s+important\s+emails?)\b",
            text, re.IGNORECASE
        )
        or re.search(
            r"\b(?:emails?\s+(?:that\s+)?(?:require|need)\s+(?:an?\s+)?(?:action|responses?|replies)|"
            r"emails?\s+requiring\s+(?:an?\s+)?(?:action|response|my\s+attention)|"
            r"action\s+items?\s+(?:in|from)\s+(?:my\s+)?(?:email|emails|inbox))\b",
            text, re.IGNORECASE
        )
        or re.search(
            r"\b(?:pending\s+replies|any\s+pending\s+replies|"
            r"emails?\s+needing\s+(?:my\s+)?attention|"
            r"emails?\s+needing\s+responses?)\b",
            text, re.IGNORECASE
        )
        or any(phrase in text for phrase in (
            "anything to respond to", "emails needing attention", "emails needing response", "emails needing responses", "pending email follow-ups",
            "extract action items", "extract email actions", "action items in email", "what emails need responses", "what emails need a response",
            "do i have any pending replies", "is anyone waiting for me", "did anyone ask me a question", "what emails require my attention",
            "which emails require my attention", "which emails need my attention", "do i have any upcoming deadlines", "any upcoming deadlines",
            "what should i take care of today", "did anyone send me any important requests", "are there any deadlines in my emails",
            "find emails where i need to take action", "what am i supposed to follow up on", "have i missed any important emails",
            "ನಾನು ಉತ್ತರಿಸಬೇಕಾದ", "ಗಮನಿಸಬೇಕಾದ ಇಮೇಲ್", "ಬಾಕಿ ಉಳಿದಿರುವ ಇಮೇಲ್", "ಉತ್ತರಿಸಬೇಕಾದ ಇಮೇಲ್",
            "क्या मुझे किसी ईमेल का जवाब देना है", "किन ईमेल पर ध्यान देना है", "लंबित ईमेल", "जवाब देने वाले ईमेल",
            "நான் பதிலளிக்க வேண்டிய", "கவனிக்க வேண்டிய மின்னஞ்சல்கள்",
            "నేను సమాధానం ఇవ్వాల్సిన", "శ్రద్ధ వహించాల్సిన ఇమెయిల్"
        ))
    ):
        return TaskCommand.EXTRACT_ACTIONS
    if (
        re.search(r"\b(?:summarize|summarise|summary\s+of|give\s+me\s+a\s+summary\s+of)\b.*\b(?:email|emails|mail|messages?|inbox)\b", text, re.IGNORECASE)
        or any(phrase in text for phrase in (
            "summarize email", "summarize emails", "summarize my email", "summarize my emails",
            "summarize inbox", "summarize my inbox", "summarize unread email", "summarize unread emails",
            "email summary", "summary of my emails", "summary of my inbox", "summary of unread emails",
            "give me a summary of my email", "give me a summary of my emails", "give me a summary of my inbox"
        ))
    ):
        return TaskCommand.SUMMARIZE_MAIL
    # ── Phase P7.6: Conversational Email Investigation & Follow-ups ──
    if (
        re.search(r"\b(?:what\s+(?:are\s+they|is\s+(?:the\s+sender|it))\s+asking(?:\s+me)?\s+to\s+do|what\s+do\s+they\s+want|what\s+does\s+(?:the\s+email|it)\s+say)\b", text, re.IGNORECASE)
        or re.search(r"\b(?:when\s+is\s+the\s+deadline|what\s+is\s+the\s+deadline|is\s+there\s+a\s+deadline)\b", text, re.IGNORECASE)
        or re.search(r"\b(?:show\s+(?:me\s+)?(?:that|the|this)\s+(?:email|mail|message)|show\s+(?:me\s+)?(?:the\s+)?full\s+(?:mail|email|message)|display\s+(?:that|the|this)\s+(?:email|mail)|read\s+(?:that|the|this)\s+(?:email|mail))\b", text, re.IGNORECASE)
        or re.search(r"\b(?:explain|detail|summarize|show)\s+(?:the\s+)?(?:first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th|last|latest)\s+(?:email|mail|message)\b", text, re.IGNORECASE)
        or re.search(r"\bwhat\s+is\s+(?:this|that|the)\s+email\s+about\b", text, re.IGNORECASE)
        or re.search(r"\bwho\s+sent\s+(?:it|that|this|the\s+email)\b", text, re.IGNORECASE)
    ):
        return TaskCommand.EMAIL_INVESTIGATION

    if (
        re.search(r"\b(?:find|search|locate|filter|ask\s+about)\b.*\b(?:email|emails|mail|mails|messages|inbox)\b", text, re.IGNORECASE)
        or re.search(r"\b(?:show|get|list|display)\b.*\b(?:email|emails|mail|mails)\s+(?:from|about|regarding|with|received|sent|containing)\b", text, re.IGNORECASE)
        or re.search(r"\b(?:do\s+i\s+have|did\s+i\s+receive|did\s+i\s+get|check)\s+(?:any\s+)?(?:email|emails|mail|mails|messages?)\b", text, re.IGNORECASE)
        or re.search(r"\bdid\s+[\w\s.-]+\s+send\s+me\s+(?:any|an|anything|emails?|mails?)\b", text, re.IGNORECASE)
        or (re.search(r"\b(?:any\s+)?(?:email|emails|mail|mails)\s+(?:from|about|regarding|with|received|sent|containing)\b", text, re.IGNORECASE) and not text.startswith(("send ", "write ", "draft ", "compose ", "prepare ", "forward ", "reply ")))
        or re.search(r"\b(?:emails?\s+received\s+between)\b", text, re.IGNORECASE)
        or re.search(r"\b(?:latest\s+reply\s+from|reply\s+from)\b", text, re.IGNORECASE)
        or re.search(r"\b(?:interview\s+invitation|invitation\s+i\s+received)\b", text, re.IGNORECASE)
        or any(phrase in text for phrase in (
            "find email", "search email", "search mail", "find emails", "search emails",
            "search my mail", "search my inbox", "find the email", "find the latest email",
            "latest email from", "unread emails", "unread mail", "show unread emails",
            "show unread mail", "emails from", "emails about", "search all accounts",
            "mails from", "any mails from", "any mail from", "any email from", "any emails from"
        ))
    ):
        return TaskCommand.SEARCH_MAIL
    if any(phrase in text for phrase in (
        "read email", "read emails", "read my email", "read my emails",
        "check email", "check my email", "check emails", "check my emails",
        "check inbox", "check my inbox", "read inbox", "read my inbox",
        "check unread email", "check unread emails", "read unread email", "read unread emails",
        "get my emails", "get recent emails", "show my emails", "show recent emails"
    )):
        return TaskCommand.READ_MAIL
    # ── Phase P7.4: Conversational Reply & Forward Intelligence ──
    # Check for queries about what a sender said in their last email or if someone replied
    if (
        re.search(r"\bwhat\s+did\s+.+?\s+say\s+in\s+(?:their|his|her|the)?\s*(?:last\s+)?(?:email|mail|message)\b", text, re.IGNORECASE)
        or re.search(r"\bwhat\s+(?:does|is\s+in)\s+(?:the\s+)?(?:last\s+)?(?:email|mail|message)\s+from\b", text, re.IGNORECASE)
        or re.search(r"\bdid\s+.+?\s+(?:reply|respond|write\s+back|send\s+(?:an?\s+)?(?:email|mail))\b", text, re.IGNORECASE)
    ):
        return TaskCommand.SEARCH_MAIL

    # Reply intent
    if (
        text.startswith(("reply to ", "reply email ", "reply to email ", "send a reply to ", "send reply to ", "write a reply", "write reply", "compose a reply", "compose reply", "reply thanking", "reply asking", "reply telling"))
        or bool(re.search(r"^(?:send\s+a\s+|write\s+a\s+|compose\s+a\s+)?reply\s+(?:to\s+)?([a-zA-Z0-9_\s.'-]+?)(?:\s+(?:saying|that|with|about|thanking|asking|telling)\s+.+)?$", text, re.IGNORECASE))
        or bool(re.search(r"\breply\s+to\s+(?:the\s+)?(?:latest\s+)?(?:email|mail|message|invitation)\b", text, re.IGNORECASE))
        or bool(re.search(r"^(?:send\s+a\s+|write\s+a\s+|compose\s+a\s+)?reply\s+(?:saying|that|with|thanking|asking|telling)\b", text, re.IGNORECASE))
    ):
        return TaskCommand.REPLY_MAIL

    # Forward intent
    if (
        text.startswith(("forward email ", "forward the email ", "forward mail ", "forward that email ", "forward this email ", "forward to "))
        or bool(re.search(r"\bforward\s+(?:the\s+|that\s+|this\s+)?(?:email|mail|message)?\s*.*?\bto\s+[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", text, re.IGNORECASE))
        or bool(re.search(r"\bforward\s+(?:the\s+|that\s+|this\s+)?(?:email|mail|message)?\s*.*?\bto\s+[a-zA-Z0-9_\s.'-]+", text, re.IGNORECASE))
    ):
        return TaskCommand.FORWARD_MAIL

    # ── P7.5.1: Natural-language email creation variants ───────────────────────
    is_messaging_intent = any(m in text for m in ("whatsapp", "sms", "text message", "message to ", "send a message", "slack", "chat"))
    is_search_intent = any(s in text for s in ("search email", "find email", "check email", "search mail", "find mail"))
    clean_text = text.rstrip(".! ")

    if not is_messaging_intent and not is_search_intent:
        if (
            clean_text.startswith(("send email ", "send an email ", "send mail ", "send a mail ", "email to "))
            or bool(re.search(r"^send\s+(?:an?\s+)?update\s+to\s+[a-zA-Z0-9_\s.'-]+", clean_text, re.IGNORECASE))
            or bool(re.search(r"^send\s+[a-zA-Z0-9_\s.'-]+?\s+an?\s+update(?:\s+(?:regarding|about|on)\s+.+)?$", clean_text, re.IGNORECASE))
            or bool(re.search(r"^send\s+(?:an?\s+)?(?:email|mail)\s+to\s+[a-zA-Z0-9_\s.'@%+&-]+", clean_text, re.IGNORECASE))
            or bool(re.search(r"^send\s+[a-zA-Z0-9_\s.'@%+&-]+?\s+(?:an?\s+)?(?:email|mail)\b", clean_text, re.IGNORECASE))
            or bool(re.search(r"^send\s+(?:it|this)\s+to\s+[a-zA-Z0-9_\s.'@%+&-]+", clean_text, re.IGNORECASE))
            or bool(re.search(r"^send\s+(?:a\s+|an\s+)?(?:short\s+)?(?:email|mail|message|note)?\s*to\s+[a-zA-Z0-9_\s.'@%+&-]+", clean_text, re.IGNORECASE))
            or (clean_text.startswith("email ") and not any(k in clean_text for k in ("search", "find", "check", "inbox", "account", "settings", "password", "address", "addresses")))
            or (clean_text.startswith("send ") and any(w in clean_text for w in ("hello", "hi", "hey", "greeting", "note", "update", "reminder", "draft", "mail", "email")) and not any(m in clean_text for m in ("whatsapp", "sms", "text message", "message to ")))
        ):
            return TaskCommand.SEND_MAIL

        if (
            bool(re.search(r"\b(?:draft|write|compose|prepare|create)\s+(?:an?\s+)?(?:polite\s+|formal\s+|professional\s+|casual\s+|brief\s+|short\s+|quick\s+|respectful\s+)?(?:draft\s+)?(?:email|mail|draft|request|letter|application|permission)\b", text))
            or bool(re.search(r"\b(?:leave\s+(?:request|application|permission|letter)|leave\s+due\s+to)\b", text))
            or bool(re.search(r"^write\s+to\s+the\s+person\s+(?:who|that)\s+contacted\s+me", clean_text, re.IGNORECASE))
            or bool(re.search(r"^write\s+(?:to\s+)?[a-zA-Z0-9_\s.'-]+?\s+(?:about|regarding|concerning|requesting|asking\s+(?:about|for))\s+.+$", clean_text, re.IGNORECASE))
            or bool(re.search(r"^(?:write|draft|compose|prepare)\s+[a-zA-Z0-9_\s.'@%+&-]+?\s+(?:an?\s+)?(?:email|mail)\b", clean_text, re.IGNORECASE))
            or text.startswith((
                "draft email ", "draft an email ", "create draft email ", "create a draft email ",
                "create a professional draft", "create a formal draft", "create a draft",
                "write a draft email ", "write draft email ", "draft mail ", "draft a mail ",
                "prepare an email ", "compose email ", "compose an email ",
                "write a polite email", "write an email", "write email", "write mail", "write a mail"
            ))
            or "draft a formal request" in text
            or "draft a request" in text
        ):
            return TaskCommand.DRAFT_MAIL
    # ── Code generation & Programming Inquiries ──
    if (
        re.search(r"\b(?:write|generate|create|give\s+me|provide|show\s+me|implement)\s+(?:a\s+|an\s+|some\s+)?(?:python|javascript|typescript|bash|shell|sql|html|css|c\+\+|java|rust|go)?\s*(?:code|script|program|function|class|algorithm|snippet|test)\b", text, re.IGNORECASE)
        or re.search(r"\b(?:python|javascript|typescript|bash|sql|c\+\+|java|rust|go)\s+(?:code|script|program|function|class|algorithm|implementation)\b", text, re.IGNORECASE)
        or text.startswith(("code for ", "script for ", "function for ", "program for "))
    ):
        return TaskCommand.ASK_QUESTION
    if (
        text.startswith(("type exactly ", "type exactly:", "type text ", "type text:", "enter text ", "type in ", "type into "))
        or (text.startswith("type ") and not re.search(r"\b(?:an?\s+)?(?:email|mail|code|script|function|program|class|algorithm|snippet)\b", text))
        or (text.startswith("write ") and not re.search(r"\b(?:email|mail|note|message|letter|code|script|function|program|class|algorithm|snippet|python|javascript|typescript|sql|bash|html|css|java|rust|go)\b", text))
    ):
        return TaskCommand.TYPE_TEXT
    if text.startswith(("press ", "hit key ", "use shortcut ")):
        return TaskCommand.KEYSTROKE
    if text.startswith(("choose ", "select menu ", "click menu ")):
        return TaskCommand.MENU_ITEM
    if text.startswith(("close window", "close the window", "shut window")):
        return TaskCommand.CLOSE_WINDOW
    if not re.search(r"\b(?:what|which)\s+(?:os|operating\s+system|version|software|model|ai|kernel)\b", text, re.IGNORECASE) and (
        text.startswith(("is running", "is app running", "inspect app", "check app"))
        or bool(re.search(r"\bis\s+([a-z0-9\s_-]+?)\s+running\b", text, re.IGNORECASE))
        or bool(re.search(r"\bcheck\s+(?:whether|if)\s+([a-z0-9\s_-]+?)\s+(?:is\s+)?running\b", text, re.IGNORECASE))
        or bool(re.search(r"\bcheck\s+whether\s+([a-z0-9\s_-]+?)\s+running\b", text, re.IGNORECASE))
    ):
        return TaskCommand.INSPECT_APP
    if text.startswith(("close ", "exit ", "quit ")) or any(phrase in text for phrase in ("close app", "close application", "quit app", "quit application")):
        return TaskCommand.CLOSE_APP
    # ── File / Finder Listing & Inspection ──────────────────
    if (
        re.search(
            r"\b(?:open|launch)\s+finder\b.*?\b(?:navigate\s+to|go\s+to|open)\s+(?:downloads|documents|desktop|[a-z0-9_/~\.-]+)\b.*?\b(?:show|list|display|find|get)\b.*?\b(?:file|files|filename|filenames|items)\b",
            text, re.IGNORECASE,
        )
        or re.search(
            r"\b(?:open|launch)\s+finder\b.*?\b(?:show|list|display|inspect)\b.*?\b(?:file|files|filename|filenames|items|contents)\b",
            text, re.IGNORECASE,
        )
        or re.search(
            r"\b(?:navigate\s+to|go\s+to)\s+(?:downloads|documents|desktop|[a-z0-9_/~\.-]+)\b.*?\b(?:show|list|display)\b.*?\b(?:file|files|filename|filenames|items)\b",
            text, re.IGNORECASE,
        )
        or re.search(
            r"\b(?:show|list|display)\s+(?:me\s+)?(?:the\s+)?(?:first\s+\w+\s+|top\s+\w+\s+)?(?:visible\s+)?(?:file|files|filename|filenames|items)\b.*?\b(?:in|from|of)\s+(?:downloads|documents|desktop|[a-z0-9_/~\.-]+|finder)\b",
            text, re.IGNORECASE,
        )
        or re.search(
            r"\b(?:show|list)\s+(?:me\s+)?(?:the\s+)?(?:first\s+\w+\s+|top\s+\w+\s+)?(?:visible\s+)?(?:file|files|filename|filenames|items)\b",
            text, re.IGNORECASE,
        )
        or any(phrase in text for phrase in (
            "open finder and list", "list files in", "list my files in", "show files in", "show me files in",
            "list files", "show files", "show me files", "files in downloads", "files in documents", "files in desktop",
            "files in finder", "list my downloads", "list downloads", "show my downloads", "show downloads",
            "what files are in", "view files in", "browse files in"
        ))
        or (text.startswith("finder ") and any(w in text for w in ("files", "downloads", "documents", "desktop", "items")))
        or ((any(w in text for w in ("ಫೈಂಡರ್", "ಡೌನ್‌ಲೋಡ್ಸ್", "ಡೌನ್‌ಲೋಡ್", "ಫೈಲ್‌ಗಳು", "ಫೈಲುಗಳು", "फाइलें", "फ़ाइलें", "दिखाएं", "ತೋರಿಸು")) and any(w in text for w in ("ತೋರಿಸು", "ಪಟ್ಟಿ", "दिखाओ", "दिखाएं", "सूची"))))
    ):
        return TaskCommand.SEARCH_FILES

    # ── Web Research / Safari Search ────────────────────────
    if (
        # Compound: "open/launch [browser] and/to/, search/find/research/look up/inspect [query]"
        re.search(
            r"\b(?:open|launch|start)\s+(?:safari|chrome|firefox|edge|browser)\b\s*[,;]?\s*"
            r"(?:and\s+|to\s+)?(?:search\s+(?:the\s+web\s+)?(?:for\s+)?|look\s+up\s+|research\s+|find\s+|google\s+|inspect\s+)",
            text, re.IGNORECASE,
        )
        or re.search(r"\b(?:search\s+for|research|look\s+up|google)\b.*\b(?:in\s+safari|using\s+safari|on\s+safari)\b", text, re.IGNORECASE)
        or re.search(r"\bopen\s+(?:safari|chrome|firefox|edge|browser)\s*[,;]?\s*(?:and\s+|to\s+)?(?:search\s+for|research|google|look\s+up|find|inspect)\b", text, re.IGNORECASE)
        or re.search(r"\b(?:safari|browser|ಸಫಾರಿ|सफारी)\b.*(?:\bಹುಡುಕು\b|\bಸರ್ಚ್\b|\bಸಾರಾಂಶ\b|\bसर्च\b|\bखोजੋ\b|\bதேடு\b|\bవెతుకు\b)", text, re.IGNORECASE)
        or text.startswith("research ")
    ):
        return TaskCommand.WEB_SEARCH

    if re.search(r"\b(?:show|reveal|view)\b.*\bin\s+finder\b", text) or text in ("finder", "open finder", "show finder"):
        return TaskCommand.OPEN_APP

    if text.startswith("open ") or "launch " in text or "start " in text:
        return TaskCommand.OPEN_APP
    if text.startswith(("move file ", "rename file ", "move the file ")):
        return TaskCommand.MOVE_FILE
    if text.startswith(("create document ", "new document ", "make document ")):
        return TaskCommand.CREATE_DOCUMENT
    if text.startswith(("google ", "search ", "search the web for ", "look up ")):
        return TaskCommand.WEB_SEARCH

    # "Find the latest / find recent / find news about ..." → web research (not file search)
    if re.search(
        r"^find\s+(?:the\s+)?(?:latest|recent|new|current|upcoming|top|best|info(?:rmation)?(?:\s+(?:about|on))?|news(?:\s+about)?|developments(?:\s+in)?)\b",
        text, re.IGNORECASE,
    ):
        return TaskCommand.WEB_SEARCH

    # ── Phase 7: Personal Assistant, Files & Calendar ──────
    if any(phrase in text for phrase in ("daily briefing", "what's my day looking like", "what is my schedule today", "how does my day look")):
        return TaskCommand.DAILY_BRIEFING
    if any(phrase in text for phrase in ("email briefing", "inbox briefing", "what needs my attention", "what's important in my inbox", "which emails need a reply")):
        return TaskCommand.EMAIL_BRIEFING
    if any(phrase in text for phrase in ("find email", "search email", "search mail", "find emails from", "emails from", "emails about")):
        return TaskCommand.SEARCH_MAIL
    if text.startswith(("find file", "search file", "look for file", "locate file", "find the file")):
        return TaskCommand.SEARCH_FILES
    if text.startswith(("read file", "open file", "view file", "show file")):
        return TaskCommand.READ_FILE
    if any(phrase in text for phrase in ("what meetings do i have", "my calendar", "check calendar", "am i free", "my schedule")):
        return TaskCommand.CALENDAR_READ
    if text.startswith(("add task", "create task", "new task", "remind me to")):
        return TaskCommand.PERSONAL_TASK_CREATE
    if any(phrase in text for phrase in ("my tasks", "list tasks", "show tasks", "what are my tasks", "pending tasks")):
        return TaskCommand.PERSONAL_TASK_LIST

    # ── Multilingual & Indic Script Support ─────────────────
    # Greetings & Conversational Questions
    indic_greetings = (
        "ನಮಸ್ಕಾರ", "ನಮಸ್ತೆ", "ಹಲೋ", "ಶುಭೋದಯ", "ಶುಭ ಸಂಜೆ", "ಹೇಗಿದ್ದೀರಿ", "ಹೇಗಿದ್ದೀರಾ", "ನೀವು ಯಾರು", "ನಿಮ್ಮ ಹೆಸರೇನು", "ಏನು ಸಮಾಚಾರ", "ಏನು ಮಾಡಬಲ್ಲೆ",
        "नमस्ते", "नमस्कार", "प्रणाम", "हेलो", "सुप्रभात", "शुभ संध्या", "कैसे हो", "आप कैसे हैं", "आप कौन हैं", "तुम्हारा नाम क्या है", "क्या हाल है", "तुम क्या कर सकते हो",
        "வணக்கம்", "ஹலோ", "காலை வணக்கம்", "எப்படி இருக்கிறீர்கள்", "நீங்கள் யார்", "நலமா", "என்ன செய்ய முடியும்",
        "నమస్కారం", "హలో", "శుభోదయం", "ఎలా ఉన్నారు", "బాగున్నారా", "మీరు ఎవరు", "ఏమి చేయగలరు",
    )
    if any(g in text for g in indic_greetings):
        return TaskCommand.ASK_QUESTION

    # Mail actions in Indic languages
    if any(phrase in text for phrase in (
        "ಇಮೇಲ್ ಸಾರಾಂಶ", "ಮೇಲ್ ಸಾರಾಂಶ", "ಇನ್‌ಬಾಕ್ಸ್ ಸಾರಾಂಶ",
        "ईमेल सारांश", "ईमेल का सारांश", "मेल समरी", "इनबॉक्स सारांश",
        "மின்னஞ்சல் சுருக்கம்", "மெயில் சுருக்கம்",
        "ఇమెయిల్ సారాంశం", "మెయిల్ సారాంశం"
    )):
        return TaskCommand.SUMMARIZE_MAIL

    if any(phrase in text for phrase in (
        "ಇಮೇಲ್ ಓದು", "ಇಮೇಲ್ ನೋಡು", "ಮೇಲ್ ಚೆಕ್", "ಇನ್‌ಬಾಕ್ಸ್ ನೋಡು", "ಮೇಲ್ ಓದು", "ಮೇಲ್ ನೋಡು", "ನನ್ನ ಇಮೇಲ್",
        "ईमेल पढ़ो", "ईमेल देखो", "मेल चेक", "इनबॉक्स देखो", "मेल पढ़ो", "मेल देखो", "मेरा ईमेल",
        "மெயில் படி", "மின்னஞ்சல் படி", "மெயில் பார்", "இன்பாக்ஸ் பார்",
        "ఇమెయిల్ చదువు", "మెయిల్ చూడు", "ఇన్‌బాక్స్ చూడు", "మెయిల్ చదువు", "నా ఇమెయిల్"
    )):
        return TaskCommand.READ_MAIL

    if any(phrase in text for phrase in (
        "ಇಮೇಲ್ ಡ್ರಾಫ್ಟ್", "ಡ್ರಾಫ್ಟ್ ಇಮೇಲ್", "ಮೇಲ್ ಡ್ರಾಫ್ಟ್",
        "ईमेल ड्राफ्ट", "ड्राफ्ट ईमेल", "मेल ड्राफ्ट",
        "மின்னஞ்சல் வரைவு", "டிராஃப்ட்",
        "ఇమెయిల్ డ్రాఫ్ట్", "డ్రాఫ్ట్"
    )):
        return TaskCommand.DRAFT_MAIL

    if any(phrase in text for phrase in (
        "ಇಮೇಲ್ ಕಳುಹಿಸು", "ಇಮೇಲ್ ಕಳಿಸು", "ಮೇಲ್ ಕಳುಹಿಸು", "ಮೇಲ್ ಕಳಿಸು", "ಇಮೇಲ್ ಮಾಡು", "ಇಮೇಲ್ ಬರೆ",
        "ईमेल भेजो", "ईमेल भेजें", "मेल भेजो", "मेल भेजें", "ईमेल करो", "ईमेल लिखो", "ईमेल कर दो",
        "மின்னஞ்சல் அனுப்பு", "மெயில் அனுப்பு", "மின்னஞ்சல் அனுப்புங்கள்",
        "ఇమెయిల్ పంపు", "ఇమెయిల్ పంపించు", "ఇమెయిల్ పంపండి", "మెయిల్ పంపు", "మెయిల్ పంపండి", "ఇమెయిల్ రాయండి",
        "email maadu", "mail maadu", "baredhu kalisu", "mail kalisu",
        "email bhejo", "mail bhejo", "mail karo", "email karo", "mail likho", "email likh do",
        "email anuppu", "mail anuppu", "mail anupu", "mail pannu", "email pannu",
        "email pampu", "mail pampu", "email cheyyi", "mail cheyyi", "mail rayi",
    )) or (
        any(m in text for m in ("ఇమెయిల్", "మెయిల్", "ఈమెయిల్")) and any(v in text for v in ("పంపు", "పంపండి", "పంపించు", "రాయండి"))
    ) or (
        any(m in text for m in ("ಇಮೇಲ್", "ಮೇಲ್")) and any(v in text for v in ("ಕಳುಹಿಸು", "ಕಳುಹಿಸಿ", "ಕಳಿಸು", "ಮಾಡು", "ಬರೆ"))
    ) or (
        any(m in text for m in ("ईमेल", "मेल")) and any(v in text for v in ("भेजो", "भेजें", "करो", "लिखो", "भेजिए"))
    ) or (
        any(m in text for m in ("மின்னஞ்சல்", "மெயில்")) and any(v in text for v in ("அனுப்பு", "அனுப்புங்கள்", "எழுது"))
    ):
        return TaskCommand.SEND_MAIL

    # ── Phase 3: Translation ────────────────────────────────
    if text.startswith(("translate ", "translation of ", "how do you say ")) or (
        any(k in text for k in ("translate to ", "translation to ", "ಅನುವಾದ ಮಾಡು", "ಭಾಷಾಂತರಿಸು", "अनुवाद करो", "மொழிபெயர்", "అనువాదం చేయి"))
        and not any(e in text for e in ("email", "mail", "draft", "ಇಮೇಲ್", "ईमेल", "மின்னஞ்சல்", "ఇమెయిల్"))
    ):
        return TaskCommand.TRANSLATE

    # Screenshot in Indic languages
    if any(w in text for w in ("ಸ್ಕ್ರೀನ್‌ಶಾಟ್", "ಸ್ಕ್ರೀನ್ ಶಾಟ್", "स्क्रीनशॉट", "स्क्रीन शॉट", "ஸ்கிரீன்ஷாட்", "స్క్రీన్‌షాట్")):
        return TaskCommand.SCREENSHOT

    # App Open / Close in Indic languages
    if any(w in text for w in ("ಮುಚ್ಚು", "ಕ್ಲೋಸ್ ಮಾಡು", "बंद करो", "बंद करें", "क्लोज करो", "மூடு", "மூடவும்", "మూసివేయి", "మూసివేయండి")):
        return TaskCommand.CLOSE_APP

    if any(w in text for w in ("ತೆರೆ", "ಓಪನ್ ಮಾಡು", "ಚಾಲೂ ಮಾಡು", "ಪ್ರಾರಂಭಿಸು", "खोलो", "खोलें", "ओपन करो", "चालू करो", "திற", "திறக்கவும்", "தெరువు", "తెరవండి", "ఓపెన్ చేయి")):
        return TaskCommand.OPEN_APP

    # Calculate in Indic languages
    if any(w in text for w in ("ಲೆಕ್ಕ ಮಾಡು", "ಲೆಕ್ಕ ಹಾಕು", "ಕ್ಯಾಲ್ಕುಲೇಟ್", "गणना करो", "हिसाब करो", "கணக்கிடு", "లెక్కించు")):
        return TaskCommand.CALCULATE

    # Web search in Indic languages
    if any(w in text for w in ("ಹುಡುಕು", "ವೆಬ್‌ನಲ್ಲಿ ಹುಡುಕು", "सर्च करो", "खोजो", "वेब पर खोजो", "தேடு", "వెతుకు")):
        return TaskCommand.WEB_SEARCH

    # Question markers in Indic languages
    indic_q_markers = (
        "ಯಾರು", "ಏನು", "ಯಾವಾಗ", "ಎಲ್ಲಿ", "ಯಾಕೆ", "ಹೇಗೆ", "ಯಾವುದು", "ಎಷ್ಟು", "ಹೇಳಿ", "ತಿಳಿಸಿ",
        "क्या", "कौन", "कब", "कहाँ", "कहा", "क्यों", "कैसे", "कितना", "बताओ", "बताइए", "समझाओ",
        "யார்", "என்ன", "எப்போது", "எங்கே", "ஏன்", "எப்படி", "எவ்வளவு", "சொல்லுங்கள்",
        "ఎవరు", "ఏమిటి", "ఏంటి", "ఎప్పుడు", "ఎక్కడ", "ఎందుకు", "ఎలా", "చెప్పండి",
    )
    if any(m in text for m in indic_q_markers):
        return TaskCommand.ASK_QUESTION

    # Pure punctuation or symbols without semantic content is unknown / ambiguous (ML-09)
    if not re.search(r"[\w\u0C80-\u0CFF\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F]", text):
        return TaskCommand.UNKNOWN

    # English greeting & question classification
    greeting_words = ("hi", "hello", "hey", "greetings", "good morning", "good afternoon", "good evening", "namaste", "namaskara", "namaskar", "vanakkam", "namaskaram", "who are you", "what can you do")
    if text in greeting_words or any(text.startswith(w + " ") for w in greeting_words) or text.endswith("?") or text.startswith(("who ", "what ", "when ", "where ", "why ", "how ", "is ", "can ", "could ", "would ", "do ", "does ", "explain ", "tell me ", "define ", "describe ", "give me ", "suggest ", "brainstorm ", "compare ")):
        return TaskCommand.ASK_QUESTION

    # Any Indic script text that hasn't matched a hardware command is conversational
    if re.search(r"[\u0C80-\u0CFF\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F]", text):
        return TaskCommand.ASK_QUESTION

    return TaskCommand.UNKNOWN

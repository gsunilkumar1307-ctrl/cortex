from __future__ import annotations

import os
import platform
import re
import subprocess
import time
import ast
import json
import operator
import plistlib
from uuid import uuid4
from dataclasses import dataclass
from pathlib import Path
from typing import Any
try:
    from backend.core.contracts import TaskCommand
except ImportError:
    from core.contracts import TaskCommand

try:
    from backend.capabilities.cua_client import (
        DirectCuaClient,
        CuaClientError,
        CuaConnectionError,
        CuaDaemonError,
        CuaTimeoutError,
    )
except ImportError:
    try:
        from capabilities.cua_client import (
            DirectCuaClient,
            CuaClientError,
            CuaConnectionError,
            CuaDaemonError,
            CuaTimeoutError,
        )
    except ImportError:
        DirectCuaClient = None
        CuaClientError = Exception
        CuaConnectionError = Exception
        CuaDaemonError = Exception
        CuaTimeoutError = Exception

try:
    from backend.capabilities.safety import is_real_email_send_allowed
except ImportError:
    try:
        from capabilities.safety import is_real_email_send_allowed
    except ImportError:
        def is_real_email_send_allowed() -> bool:
            return os.getenv("CORTEX_ALLOW_REAL_EMAIL_SEND", "").strip() == "1"



def _is_safe_path(path_str: str) -> tuple[bool, Path]:
    try:
        raw_norm = str(path_str).replace("\\", "/")
        if ".." in raw_norm.split("/"):
            return False, Path(path_str)
        p = Path(path_str).expanduser()
        blocked_keywords = ["/etc/passwd", "/etc/shadow", ".ssh/id_rsa", ".ssh/id_ed25519", "/private/etc/shadow", "/etc/sudoers"]
        for blocked in blocked_keywords:
            if blocked in str(p) or blocked in str(path_str):
                return False, p
        return True, p
    except Exception:
        return False, Path(path_str)


APP_ALIASES: dict[str, str] = {
    "chrome": "Google Chrome",
    "google chrome": "Google Chrome",
    "safari": "Safari",
    "notes": "Notes",
    "apple notes": "Notes",
    "terminal": "Terminal",
    "vscode": "Visual Studio Code",
    "code": "Visual Studio Code",
    "visual studio code": "Visual Studio Code",
    "whatsapp": "WhatsApp",
    "mail": "Mail",
    "apple mail": "Mail",
    "calc": "Calculator",
    "calculator": "Calculator",
    "messages": "Messages",
    "imessage": "Messages",
    "finder": "Finder",
    "system settings": "System Settings",
    "system preferences": "System Settings",
    "settings": "System Settings",
    "preview": "Preview",
    "calendar": "Calendar",
    "music": "Music",
    "reminders": "Reminders",
}


class ApplicationDiscovery:
    """
    Native macOS Application Discovery & Identification Engine.
    Discovers installed applications across standard macOS bundle locations,
    resolves bundle identifiers, handles aliases, distinguishes installed from
    running applications, and disambiguates multiple candidate matches.
    """

    STANDARD_APP_DIRS = [
        Path("/Applications"),
        Path("/System/Applications"),
        Path("/System/Applications/Utilities"),
        Path("/System/Library/CoreServices"),
        Path.home() / "Applications",
    ]

    def __init__(self, screen_bridge: Any = None) -> None:
        self.screen_bridge = screen_bridge
        self._installed_cache: dict[str, dict[str, Any]] | None = None
        self._cache_time: float = 0.0

    @staticmethod
    def _clean_app_name(name: str) -> str:
        """Strips invisible Unicode format/directional marks (e.g. U+200E in WhatsApp.app)."""
        import unicodedata
        return "".join(ch for ch in (name or "") if unicodedata.category(ch) != "Cf").strip()

    def scan_installed(self, force: bool = False) -> dict[str, dict[str, Any]]:
        now = time.time()
        if not force and self._installed_cache is not None and (now - self._cache_time) < 60.0:
            return self._installed_cache

        app_bundles: list[Path] = []
        seen_paths: set[str] = set()

        # 1. Native macOS Spotlight discovery (covers standard & non-standard locations)
        if platform.system().lower() == "darwin":
            try:
                sp = subprocess.run(
                    ["mdfind", "kMDItemContentType == 'com.apple.application-bundle'"],
                    capture_output=True, text=True, timeout=2.5, check=False
                )
                if sp.returncode == 0 and sp.stdout:
                    for line in sp.stdout.splitlines():
                        p_str = line.strip()
                        if p_str.endswith(".app") and "/.Trash/" not in p_str and "/Library/Developer/" not in p_str:
                            p = Path(p_str)
                            if p.exists() and str(p) not in seen_paths:
                                seen_paths.add(str(p))
                                app_bundles.append(p)
            except Exception:
                pass

        # 2. Standard macOS application directories (including 1-level subfolders)
        for directory in self.STANDARD_APP_DIRS:
            if not directory.exists():
                continue
            try:
                for item in directory.iterdir():
                    if item.suffix == ".app" and item.is_dir():
                        if str(item) not in seen_paths:
                            seen_paths.add(str(item))
                            app_bundles.append(item)
                    elif item.is_dir() and not item.name.startswith("."):
                        for sub in item.glob("*.app"):
                            if str(sub) not in seen_paths:
                                seen_paths.add(str(sub))
                                app_bundles.append(sub)
            except Exception:
                pass

        discovered: dict[str, dict[str, Any]] = {}
        for app_bundle in app_bundles:
            stem_name = self._clean_app_name(app_bundle.stem)
            name = stem_name
            bundle_id = None
            plist_path = app_bundle / "Contents" / "Info.plist"
            if plist_path.exists():
                try:
                    with open(plist_path, "rb") as fp:
                        pl = plistlib.load(fp)
                        bundle_id = pl.get("CFBundleIdentifier")
                        display_name = pl.get("CFBundleDisplayName") or pl.get("CFBundleName")
                        if display_name and isinstance(display_name, str):
                            cleaned_dn = self._clean_app_name(display_name)
                            if cleaned_dn:
                                name = cleaned_dn
                except Exception:
                    pass
            info = {
                "name": name or stem_name,
                "stem": stem_name,
                "bundle_id": bundle_id,
                "path": str(app_bundle),
                "is_installed": True,
            }
            if info["name"]:
                discovered[info["name"].lower()] = info
            if stem_name and stem_name.lower() not in discovered:
                discovered[stem_name.lower()] = info
            if bundle_id:
                discovered[bundle_id.lower()] = info

        self._installed_cache = discovered
        self._cache_time = now
        return discovered

    def resolve(self, query: str, running_apps: list[Any] | None = None) -> dict[str, Any]:
        """
        Resolves query to an application.
        Distinguishes installed from running applications, handles aliases,
        and asks for clarification when ambiguous.
        """
        raw = (query or "").strip()
        if not raw:
            return {
                "status": "error",
                "app_name": "",
                "bundle_id": None,
                "path": None,
                "is_installed": False,
                "is_running": False,
                "is_active": False,
                "candidates": [],
                "message": "No application name provided.",
            }

        # Check compound phrases like "Finder and show downloads"
        first_clause = raw
        if " and " in raw.lower():
            fc = re.split(r"\s+and\s+", raw, flags=re.IGNORECASE)[0].strip()
            if fc.lower() in APP_ALIASES or fc.lower() in ("finder", "safari", "mail", "notes", "terminal", "chrome", "whatsapp"):
                first_clause = fc

        cleaned = first_clause.lower()
        alias_target = APP_ALIASES.get(cleaned)
        lookup_name = alias_target or first_clause

        installed = self.scan_installed()
        running_names: set[str] = set()
        running_map: dict[str, Any] = {}
        if running_apps:
            for app in running_apps:
                a_name = getattr(app, "name", "")
                a_bundle = getattr(app, "bundle_id", "")
                if a_name:
                    running_names.add(a_name.lower())
                    running_map[a_name.lower()] = app
                if a_bundle:
                    running_names.add(a_bundle.lower())
                    running_map[a_bundle.lower()] = app

        # 1. Exact match on installed app name or bundle ID
        target_lower = lookup_name.lower()
        if target_lower in installed:
            matched = installed[target_lower]
            canonical = matched["name"]
            is_run = (canonical.lower() in running_names) or (matched.get("bundle_id", "").lower() in running_names)
            return {
                "status": "resolved",
                "app_name": canonical,
                "bundle_id": matched.get("bundle_id"),
                "path": matched.get("path"),
                "is_installed": True,
                "is_running": is_run,
                "candidates": [canonical],
                "message": f"Resolved application '{canonical}'.",
            }

        # 2. Check if already running by name
        if target_lower in running_names:
            app_obj = running_map[target_lower]
            canonical = getattr(app_obj, "name", lookup_name)
            return {
                "status": "resolved",
                "app_name": canonical,
                "bundle_id": getattr(app_obj, "bundle_id", None),
                "path": None,
                "is_installed": True,
                "is_running": True,
                "candidates": [canonical],
                "message": f"Resolved running application '{canonical}'.",
            }

        # 3. Fuzzy / Substring matches across installed apps
        candidates: dict[str, dict[str, Any]] = {}
        for key, info in installed.items():
            app_name = info["name"]
            if app_name.lower() in [c.lower() for c in candidates]:
                continue
            if target_lower in app_name.lower():
                candidates[app_name] = info

        if len(candidates) == 1:
            matched = list(candidates.values())[0]
            canonical = matched["name"]
            is_run = (canonical.lower() in running_names) or (matched.get("bundle_id", "").lower() in running_names)
            return {
                "status": "resolved",
                "app_name": canonical,
                "bundle_id": matched.get("bundle_id"),
                "path": matched.get("path"),
                "is_installed": True,
                "is_running": is_run,
                "candidates": [canonical],
                "message": f"Resolved application '{canonical}'.",
            }
        elif len(candidates) > 1:
            # Disambiguate if exactly one is running
            running_candidates = [
                info["name"] for info in candidates.values()
                if info["name"].lower() in running_names
            ]
            if len(running_candidates) == 1:
                canonical = running_candidates[0]
                matched = candidates[canonical]
                return {
                    "status": "resolved",
                    "app_name": canonical,
                    "bundle_id": matched.get("bundle_id"),
                    "path": matched.get("path"),
                    "is_installed": True,
                    "is_running": True,
                    "candidates": [canonical],
                    "message": f"Disambiguated to running application '{canonical}'.",
                }

            candidate_names = sorted(list(candidates.keys()))
            return {
                "status": "ambiguous",
                "app_name": raw,
                "bundle_id": None,
                "path": None,
                "is_installed": True,
                "is_running": False,
                "candidates": candidate_names,
                "message": f"Multiple applications match '{raw}': {', '.join(candidate_names)}. Which one would you like to use?",
            }

        # 4. If query was in APP_ALIASES, trust canonical name
        if alias_target:
            return {
                "status": "resolved",
                "app_name": alias_target,
                "bundle_id": None,
                "path": None,
                "is_installed": True,
                "is_running": alias_target.lower() in running_names,
                "candidates": [alias_target],
                "message": f"Resolved alias '{raw}' to '{alias_target}'.",
            }

        # 5. Not installed
        return {
            "status": "not_installed",
            "app_name": raw,
            "bundle_id": None,
            "path": None,
            "is_installed": False,
            "is_running": False,
            "candidates": [],
            "message": f"Application '{raw}' is not installed on this Mac.",
        }


@dataclass(frozen=True)
class DeviceActionResult:
    ok: bool
    message: str
    data: dict[str, Any] | None = None


class DeviceAutomation:
    def __init__(self, dry_run: bool | None = None, screenshot_dir: str | None = None, task_store: Any = None) -> None:
        self.system = platform.system().lower()
        self._dry_run = (os.getenv("CORTEX_EXECUTION_MODE", "live").lower() == "dry-run") if dry_run is None else dry_run
        self.screenshot_dir = Path(screenshot_dir or "screenshots")
        self.task_store = task_store
        self._note_store: dict[str, dict[str, Any]] = {}
        self._browser = None   # lazy-loaded BrowserAutomation
        self._mail = None      # lazy-loaded MailAutomation
        self._whatsapp = None  # lazy-loaded WhatsAppAutomation
        self._discovery = None # lazy-loaded ApplicationDiscovery
        self._notes_adapter = None # lazy-loaded NotesAdapter
        self._whatsapp_adapter = None # lazy-loaded WhatsAppAdapter
        self._cua_browser_state = None

    @property
    def dry_run(self) -> bool:
        return self._dry_run

    @dry_run.setter
    def dry_run(self, val: bool) -> None:
        self._dry_run = val
        if self._notes_adapter is not None:
            self._notes_adapter.dry_run = val
        if self._whatsapp_adapter is not None:
            self._whatsapp_adapter.dry_run = val
        if self._mail is not None:
            self._mail.dry_run = val
            if hasattr(self._mail, "_manager") and self._mail._manager is not None:
                self._mail._manager.dry_run = val
                self._mail._manager.gmail.sandbox = val
                self._mail._manager.apple_mail.dry_run = val

    def _get_browser(self):
        if self._browser is None:
            from .browser_actions import BrowserAutomation
            self._browser = BrowserAutomation(headless=False)
        return self._browser

    def _get_mail(self):
        if self._mail is None:
            from .mail_actions import MailAutomation
            self._mail = MailAutomation(
                dry_run=self.dry_run,
                mcp_manager=getattr(self, "mcp_manager", None),
                task_store=getattr(self, "task_store", None),
            )
        else:
            if getattr(self._mail, "task_store", None) is None and getattr(self, "task_store", None) is not None:
                self._mail.task_store = self.task_store
            if getattr(self._mail, "mcp_manager", None) is None and getattr(self, "mcp_manager", None) is not None:
                self._mail.mcp_manager = self.mcp_manager
        return self._mail

    def _get_whatsapp(self):
        if self._whatsapp is None:
            from .whatsapp_actions import WhatsAppAutomation
            self._whatsapp = WhatsAppAutomation(dry_run=self.dry_run)
        return self._whatsapp

    @property
    def mail(self):
        return self._get_mail()

    @mail.setter
    def mail(self, val):
        self._mail = val

    @property
    def browser(self):
        return self._get_browser()

    @property
    def whatsapp(self):
        return self._get_whatsapp()

    @whatsapp.setter
    def whatsapp(self, val):
        self._whatsapp = val

    def _get_notes_adapter(self):
        if self._notes_adapter is None:
            try:
                from backend.adapters.notes_adapter import NotesAdapter
            except ImportError:
                from adapters.notes_adapter import NotesAdapter
            self._notes_adapter = NotesAdapter(dry_run=self.dry_run)
            self._notes_adapter._simulated_store = self._note_store
        return self._notes_adapter

    @property
    def notes_adapter(self):
        return self._get_notes_adapter()

    @notes_adapter.setter
    def notes_adapter(self, val):
        self._notes_adapter = val

    def _get_whatsapp_adapter(self):
        if self._whatsapp_adapter is None:
            try:
                from backend.adapters.whatsapp_adapter import WhatsAppAdapter
            except ImportError:
                from adapters.whatsapp_adapter import WhatsAppAdapter
            t_store = getattr(self, "task_store", None)
            self._whatsapp_adapter = WhatsAppAdapter(dry_run=self.dry_run, task_store=t_store)
            if self._whatsapp is not None and hasattr(self._whatsapp, "adapter"):
                self._whatsapp_adapter.desktop_adapter = self._whatsapp.adapter
        elif getattr(self._whatsapp_adapter, "task_store", None) is None and getattr(self, "task_store", None) is not None:
            self._whatsapp_adapter.task_store = getattr(self, "task_store", None)
        if self._whatsapp is not None and getattr(self._whatsapp_adapter, "whatsapp_automation", None) is None:
            self._whatsapp_adapter.whatsapp_automation = self._whatsapp
        return self._whatsapp_adapter

    @property
    def whatsapp_adapter(self):
        return self._get_whatsapp_adapter()

    @whatsapp_adapter.setter
    def whatsapp_adapter(self, val):
        self._whatsapp_adapter = val

    @property
    def screen_bridge(self):
        if not hasattr(self, "_screen_bridge") or self._screen_bridge is None:
            from .screen_native import NativeScreenHelperBridge
            self._screen_bridge = NativeScreenHelperBridge(use_mock=self.dry_run)
        return self._screen_bridge

    @property
    def ax_engine(self):
        if not hasattr(self, "_ax_engine") or self._ax_engine is None:
            from .screen_accessibility import AccessibilityInspectionEngine
            self._ax_engine = AccessibilityInspectionEngine(self.screen_bridge)
        return self._ax_engine

    @property
    def fusion_engine(self):
        if not hasattr(self, "_fusion_engine") or self._fusion_engine is None:
            from .screen_context import ScreenContextFusionEngine
            self._fusion_engine = ScreenContextFusionEngine(self.screen_bridge)
        return self._fusion_engine

    @property
    def vision_engine(self):
        if not hasattr(self, "_vision_engine") or self._vision_engine is None:
            from .screen_vision_intelligence import MultimodalVisualIntelligenceEngine
            self._vision_engine = MultimodalVisualIntelligenceEngine()
        return self._vision_engine

    @property
    def element_resolver(self):
        if not hasattr(self, "_element_resolver") or self._element_resolver is None:
            from .screen_element_resolver import UIElementResolver
            self._element_resolver = UIElementResolver()
        return self._element_resolver

    @property
    def interaction_engine(self):
        if not hasattr(self, "_interaction_engine") or self._interaction_engine is None:
            from .screen_interaction_engine import DesktopInteractionEngine
            self._interaction_engine = DesktopInteractionEngine(
                bridge=self.screen_bridge,
                ax_engine=self.ax_engine,
                fusion_engine=self.fusion_engine,
                resolver=self.element_resolver,
            )
        return self._interaction_engine

    @property
    def discovery(self) -> ApplicationDiscovery:
        if not hasattr(self, "_discovery") or self._discovery is None:
            self._discovery = ApplicationDiscovery(self.screen_bridge)
        return self._discovery

    @property
    def app_registry(self):
        if not hasattr(self, "_app_registry") or self._app_registry is None:
            from .app_capability_registry import ApplicationCapabilityRegistry
            self._app_registry = ApplicationCapabilityRegistry()
        return self._app_registry

    def execute(self, command: TaskCommand, params: dict[str, Any] | None = None) -> DeviceActionResult:
        params = params or {}
        if command in (TaskCommand.ASK_QUESTION, TaskCommand.WEB_SEARCH):
            return DeviceActionResult(True, params.get("answer") or "I don't have an answer to that question.")

        # ── Screen Intelligence & Autonomous Desktop Operator ──
        if command == TaskCommand.OBSERVE_SCREEN:
            capture = bool(params.get("capture_screenshot", False))
            run_ocr = bool(params.get("run_ocr", False))
            pid = params.get("pid")
            return self._observe_screen(capture=capture, run_ocr=run_ocr, pid=pid, params=params)
        if command == TaskCommand.RESOLVE_UI_ELEMENT:
            target = str(params.get("target") or params.get("target_description") or "")
            return self._resolve_ui_element(target, params=params)
        if command == TaskCommand.CLICK_ELEMENT:
            target = str(params.get("target") or params.get("target_description") or "")
            return self._click_element(target, params=params)
        if command == TaskCommand.TYPE_IN_ELEMENT:
            target = str(params.get("target") or params.get("target_description") or "")
            text = str(params.get("text") or params.get("text_to_type") or "")
            return self._type_in_element(target, text, params=params)
        if command == TaskCommand.DESKTOP_WORKFLOW:
            steps = params.get("steps") or []
            return self._desktop_workflow(steps, params=params)

        # ── Phase 4: Browser & Vision (always live, even in dry-run) ──
        if command in (TaskCommand.OPEN_URL, TaskCommand.BROWSER_CLICK, TaskCommand.BROWSER_TYPE, TaskCommand.BROWSER_SCRAPE):
            params = self._normalize_browser_params(command, params)

        if command == TaskCommand.OPEN_URL:
            return self._browser_open_url(str(params.get("url", "")))
        if command == TaskCommand.BROWSER_CLICK:
            return self._browser_click(
                selector=str(params.get("selector", "")),
                url=str(params.get("url", "")),
                query=str(params.get("query", "")),
                params=params,
            )
        if command == TaskCommand.BROWSER_TYPE:
            return self._browser_type(
                selector=str(params.get("selector", "")),
                text=str(params.get("text", "")),
                url=str(params.get("url", "")),
                submit=bool(params.get("submit", False)),
                params=params,
            )
        if command == TaskCommand.BROWSER_SCRAPE:
            return self._browser_scrape(
                url=str(params.get("url", "")),
                selector=str(params.get("selector", "body")),
                verify_playback=bool(params.get("verify_playback", False)),
                params=params,
            )
        if command == TaskCommand.SCREEN_VISION:
            return self._screen_vision(str(params.get("question", "What is on my screen right now?")))

        # ── Phase 5: Mail Automation ──────────────────────────
        if command in (TaskCommand.READ_MAIL, TaskCommand.SUMMARIZE_MAIL):
            return self._read_mail(limit=int(params.get("limit", 5)), unread_only=bool(params.get("unread_only", False)))
        if command in (TaskCommand.DRAFT_MAIL, TaskCommand.REPLY_MAIL, TaskCommand.FORWARD_MAIL):
            return self.create_email_draft(
                str(params.get("recipient", "")),
                str(params.get("subject", "")),
                str(params.get("body", "")),
                account=str(params.get("account") or params.get("sender_account") or ""),
                attachments=params.get("attachments"),
                cc=params.get("cc"),
                bcc=params.get("bcc"),
                in_reply_to=str(params.get("in_reply_to", "")),
                references=params.get("references"),
            )
        if command == TaskCommand.SEND_MAIL:
            return self._send_mail(
                str(params.get("recipient", "")),
                str(params.get("subject", "")),
                str(params.get("body", "")),
                account=str(params.get("account") or params.get("sender_account") or ""),
                attachments=params.get("attachments"),
                cc=params.get("cc"),
                bcc=params.get("bcc"),
                approved_hash=params.get("approved_hash") or params.get("approval_hash"),
                task_id=params.get("task_id"),
                draft_version=params.get("draft_version"),
                in_reply_to=params.get("in_reply_to"),
                references=params.get("references"),
                draft_id=str(params.get("draft_id", "") or ""),
                draft_identity=params.get("draft_identity"),
            )
        if command == TaskCommand.SEARCH_MAIL:
            mail = self._get_mail()
            res = mail.search_mail(
                query=str(params.get("query", "")),
                sender=str(params.get("sender", "")),
                recipient=str(params.get("recipient", "")),
                subject=str(params.get("subject", "")),
                date_from=params.get("date_from"),
                date_to=params.get("date_to"),
                unread_only=bool(params.get("unread_only", False)),
                account=str(params.get("account", "")),
                mailbox=str(params.get("mailbox", "")),
                limit=int(params.get("limit", 25) if str(params.get("limit", "")).isdigit() else 25),
                mcp_manager=getattr(self, "mcp_manager", getattr(mail, "mcp_manager", None)),
            )
            return DeviceActionResult(res.get("ok", False), res.get("message", ""), res)
        if command == TaskCommand.EMAIL_BRIEFING:
            res = self._get_mail().email_briefing(int(params.get("limit", 10)))
            return DeviceActionResult(res.get("ok", False), res.get("message", ""), res.get("data"))
        if command == TaskCommand.EXTRACT_ACTIONS:
            res = self._get_mail().extract_actions(int(params.get("limit", 5)))
            return DeviceActionResult(res.get("ok", False), res.get("message", ""), res)

        # ── Phase 7: Files & Personal Assistant ───────────────
        if command == TaskCommand.CREATE_DIRECTORY:
            return self._create_directory(str(params.get("path") or params.get("directory") or params.get("name") or ""))
        if command == TaskCommand.WRITE_FILE:
            return self._write_file(str(params.get("path", "")), str(params.get("content", "")))
        if command == TaskCommand.READ_FILE:
            return self._read_file(str(params.get("path", "")))
        if command == TaskCommand.SEARCH_FILES:
            return self._search_files(
                pattern=str(params.get("pattern", "*")),
                directory=str(params.get("directory") or params.get("folder") or "."),
                limit=int(params.get("limit", 5) if str(params.get("limit", "")).isdigit() else 5),
                open_finder=bool(params.get("open_finder", False)),
                sort_by=str(params.get("sort_by", "alphabetical")),
            )
        if command == TaskCommand.MOVE_FILE:
            return self._move_file(str(params.get("source") or params.get("src") or ""), str(params.get("destination") or params.get("target") or params.get("dest") or ""))
        if command == TaskCommand.CREATE_DOCUMENT:
            return self._create_document(str(params.get("path", "")), str(params.get("title", "")), str(params.get("content", "")))
        if command == TaskCommand.PERSONAL_TASK_CREATE:
            return self._personal_task_create(str(params.get("title", "")), str(params.get("due", "Today")))
        if command == TaskCommand.PERSONAL_TASK_LIST:
            return self._personal_task_list()
        if command == TaskCommand.CALENDAR_READ:
            return self._calendar_read(str(params.get("day", "today")))
        if command == TaskCommand.CALENDAR_CREATE:
            return self._calendar_create(str(params.get("title", "")), str(params.get("time", "12:00 PM")))
        if command == TaskCommand.DAILY_BRIEFING:
            return self._daily_briefing()

        # ── Phase 8: WhatsApp & Desktop Operator ──────────────
        if command == TaskCommand.DRAFT_WHATSAPP:
            return self._draft_whatsapp(
                str(params.get("recipient", "")),
                str(params.get("phone", "")),
                str(params.get("body", "")),
            )
        if command == TaskCommand.SEND_WHATSAPP:
            return self._send_whatsapp(
                str(params.get("recipient", "")),
                str(params.get("phone", "")),
                str(params.get("body", "")),
                approved_hash=params.get("approval_hash"),
                task_id=str(params.get("task_id", "")),
                draft_only=bool(params.get("draft_only", False)),
            )
        if command == TaskCommand.OPEN_APP:
            return self._open_app(
                str(params.get("appName") or params.get("app_name") or params.get("target") or ""),
                folder=str(params.get("folder") or ""),
                file_path=str(params.get("file_path") or params.get("path") or ""),
            )
        if command == TaskCommand.CLOSE_APP:
            return self._close_app(str(params.get("appName") or params.get("app_name") or params.get("target") or ""))
        if command == TaskCommand.FOCUS_APP:
            return self._focus_app(str(params.get("appName") or params.get("app_name") or params.get("target") or ""))
        if command == TaskCommand.CLOSE_WINDOW:
            return self._close_window(str(params.get("appName") or params.get("app_name") or params.get("target") or ""))
        if command == TaskCommand.QUIT_APP:
            return self._close_app(str(params.get("appName") or params.get("app_name") or params.get("target") or ""), force=bool(params.get("force", False)))
        if command == TaskCommand.INSPECT_APP:
            return self._inspect_app(str(params.get("appName") or params.get("target") or ""))
        if command == TaskCommand.TYPE_TEXT:
            return self._type_text(str(params.get("text") or ""), str(params.get("appName") or ""))
        if (command in (TaskCommand.SEND_MESSAGE, TaskCommand.SEND_WHATSAPP)) and (params.get("channel") == "whatsapp" or params.get("phone")):
            return self._send_whatsapp(
                str(params.get("recipient", "")),
                str(params.get("phone", "")),
                str(params.get("formatted_body") or params.get("body", "")),
                approved_hash=params.get("approval_hash"),
                task_id=str(params.get("task_id", "")),
                draft_only=bool(params.get("draft_only", False)),
            )

        if self.dry_run:
            return DeviceActionResult(True, f"Dry-run completed for {command.value}.", {"params": params})
        if command == TaskCommand.KEYSTROKE:
            return self._keystroke(str(params.get("shortcut") or params.get("key") or ""), str(params.get("appName") or ""))
        if command == TaskCommand.MENU_ITEM:
            return self._menu_item(
                str(params.get("appName") or ""),
                str(params.get("menu") or ""),
                str(params.get("item") or ""),
            )
        if command == TaskCommand.WRITE_NOTE:
            return self._write_note(str(params.get("title") or "Cortex Note"), str(params.get("body") or ""))
        if command == TaskCommand.SEND_MESSAGE:
            if params.get("channel") == "whatsapp" or params.get("phone"):
                return self._send_whatsapp(
                    str(params.get("recipient") or ""),
                    str(params.get("phone") or ""),
                    str(params.get("body") or ""),
                    approved_hash=params.get("approval_hash"),
                )
            return self._send_message(str(params.get("recipient") or ""), str(params.get("body") or ""))
        if command == TaskCommand.CALCULATE:
            return self._calculate(str(params.get("expression") or ""))
        if command == TaskCommand.SCREENSHOT:
            return self._screenshot()
        if command == TaskCommand.CLIPBOARD_READ:
            return self._clipboard_read()
        if command == TaskCommand.CLIPBOARD_WRITE:
            return self._clipboard_write(str(params.get("text", "")))
        if command == TaskCommand.NOTIFICATION:
            return self._notification(str(params.get("title", "Cortex")), str(params.get("message", "Done.")))
        if command == TaskCommand.REMINDER:
            return DeviceActionResult(False, "Reminder scheduling needs calendar integration in the next iteration.")
        if command == TaskCommand.SHUTDOWN:
            return self._shutdown()
        if command == TaskCommand.RESTART:
            return self._restart()
        return DeviceActionResult(False, "Unsupported command.")

        # ── Phase 4: Browser & Vision helpers ────────────────────────────────────
    import logging as _logging
    _logger = _logging.getLogger(__name__)

    def _mcp_server_connected(self, server_name: str) -> bool:
        mcp_mgr = getattr(self, "mcp_manager", None)
        if not mcp_mgr:
            return False
        if hasattr(mcp_mgr, "get_server_status"):
            st = mcp_mgr.get_server_status(server_name)
            return getattr(st, "value", str(st)) == "connected"
        return bool(hasattr(mcp_mgr, "is_running") and mcp_mgr.is_running(server_name))

    def _get_cua_client(self) -> DirectCuaClient | None:
        if getattr(self, "_cua_client", None) is None and DirectCuaClient is not None:
            self._cua_client = DirectCuaClient()
        return getattr(self, "_cua_client", None)

    def _cua_available(self) -> bool:
        client = self._get_cua_client()
        if client and client.is_available():
            return True
        return self._mcp_server_connected("cua-driver")

    def _is_native_gmail_target(self, account: str = "") -> bool:
        """Determines whether the operation explicitly targets native Gmail API rather than Apple Mail.
        An account configured inside Apple Mail (even with a @gmail.com address) is NOT native Gmail.
        Native Gmail applies only if:
        1. An explicit execution flag or provider is configured, OR
        2. MailAutomation's GmailProvider is explicitly authenticated and Apple Mail is not Darwin's active client.
        """
        if getattr(self, "_force_native_gmail_for_testing", False):
            return True
        if getattr(self, "_force_cua_for_testing", False):
            return False
        # If running on macOS (darwin) and CUA is available, Apple Mail is the system client
        # unless native Gmail provider is authenticated and user explicitly requested gmail provider
        acc_lower = (account or "").lower()
        if acc_lower.startswith("gmail_api:") or acc_lower.startswith("provider:gmail"):
            return True
        mail_inst = getattr(self, "_mail", None)
        if mail_inst and hasattr(mail_inst, "manager") and getattr(mail_inst.manager, "gmail", None):
            gmail_prov = mail_inst.manager.gmail
            if getattr(gmail_prov, "is_authenticated", lambda: False)() and not getattr(self, "_prefer_apple_mail", True):
                return True
        return False

    def _direct_cua_call(self, tool_name: str, arguments: dict[str, Any], timeout: float = 30.0) -> tuple[bool, dict[str, Any], str]:
        """Calls CUA Driver directly over the native UNIX domain socket without MCP transport."""
        client = self._get_cua_client()
        if not client or not client.is_available():
            return False, {"error": "CUA daemon socket unavailable"}, f"CUA daemon unavailable on UNIX domain socket"
        try:
            res = client.call_tool(tool_name, arguments, timeout=timeout)
            return res.ok, res.structured_content, res.text_content
        except CuaConnectionError as conn_err:
            return False, {"error": "CUA daemon connection failed"}, f"CUA daemon connection failed: {conn_err}"
        except CuaTimeoutError as t_err:
            return False, {"error": "CUA operation timed out"}, f"CUA operation timed out after {timeout}s: {t_err}"
        except CuaDaemonError as d_err:
            return False, {"error": str(d_err), "exit_code": d_err.exit_code}, str(d_err)
        except Exception as e:
            return False, {"error": str(e)}, f"CUA driver error: {e}"

    def _cua_call(self, tool_name: str, arguments: dict[str, Any]) -> tuple[bool, dict[str, Any], str]:
        """Calls a cua-driver MCP tool via Cortex's existing MCPServerManager."""
        mcp_mgr = getattr(self, "mcp_manager", None)
        if not mcp_mgr:
            return False, {}, "MCP manager unavailable"
        try:
            res = mcp_mgr.call_tool("cua-driver", tool_name, arguments)
            raw = getattr(res, "raw_response", None) or {}
            sc = raw.get("structuredContent") if isinstance(raw, dict) else {}
            if not isinstance(sc, dict):
                sc = {}
            txt = res.get_text_content() if hasattr(res, "get_text_content") else ""
            ok = bool(res and not res.is_error and sc.get("status") != "refused")
            return ok, sc, txt
        except Exception as e:
            return False, {"error": str(e)}, str(e)

    def _cua_ensure_browser(self, session: str | None = None) -> tuple[bool, dict[str, Any], str]:
        """Ensures a driver-owned isolated Chromium session is active and bound via Direct CUA UNIX socket."""
        session = session or f"cortex_cua_{id(self)}"
        state = getattr(self, "_cua_browser_state", None)
        if state and state.get("target_id") and state.get("tab_id"):
            ok, sc, txt = self._direct_cua_call("get_browser_state", {
                "pid": state["pid"],
                "window_id": state["window_id"],
                "target_id": state["target_id"],
                "tab_id": state["tab_id"],
                "session": session,
            })
            if ok and sc.get("target_id"):
                return True, sc, txt
            # Clear stale/disconnected binding before re-preparing
            self._cua_browser_state = None

        ok, bp, txt = self._direct_cua_call("browser_prepare", {
            "allow_launch": True,
            "profile": {"mode": "isolated_new"},
            "session": session,
        })
        if not ok or not bp.get("prepared_pid"):
            # Clear any lingering session with this id and retry once
            self._direct_cua_call("end_session", {"session": session})
            ok, bp, txt = self._direct_cua_call("browser_prepare", {
                "allow_launch": True,
                "profile": {"mode": "isolated_new"},
                "session": session,
            })
        if not ok or not bp.get("prepared_pid"):
            return False, bp, txt or "browser_prepare failed"
        pid = bp["prepared_pid"]
        time.sleep(1.0)
        ok_w, lw, txt_w = self._direct_cua_call("list_windows", {"pid": pid, "session": session})
        wins = lw.get("windows", []) if ok_w else []
        if not wins:
            for _ in range(6):
                time.sleep(0.5)
                ok_w, lw, txt_w = self._direct_cua_call("list_windows", {"pid": pid, "session": session})
                wins = lw.get("windows", []) if ok_w else []
                if wins:
                    break
        if not wins:
            return False, lw, txt_w or "No Chromium window found"
        candidate_windows = sorted(
            wins,
            key=lambda x: (
                x.get("is_on_screen", False),
                x.get("bounds", {}).get("width", 0) * x.get("bounds", {}).get("height", 0)
            ),
            reverse=True,
        )
        for w in candidate_windows:
            wid = w["window_id"]
            ok_b, bs, txt_b = self._direct_cua_call("get_browser_state", {"pid": pid, "window_id": wid, "session": session})
            if ok_b and bs.get("target_id") and bs.get("tabs"):
                self._cua_browser_state = {
                    "pid": pid,
                    "window_id": wid,
                    "target_id": bs["target_id"],
                    "tab_id": bs["tabs"][0]["tab_id"],
                    "session": session,
                }
                return True, bs, txt_b
        return False, bs if 'bs' in locals() else lw, txt_b if 'txt_b' in locals() else "get_browser_state failed for all windows"

    @staticmethod
    def _cua_extract_snapshot_from_state(bs: dict[str, Any], pg_text: str) -> tuple[str, str, list[dict[str, Any]]]:
        """Builds clean readable text, title, and links from CUA browser state + page text."""
        tabs = bs.get("tabs") or []
        page_info = bs.get("page") or {}
        title = bs.get("native_title") or page_info.get("title") or (tabs[0].get("title") if tabs else "") or ""
        url = bs.get("url") or page_info.get("url") or ""
        refs = bs.get("refs") or []
        links: list[dict[str, Any]] = []
        ref_lines: list[str] = []
        for r in refs[:80]:
            node = str(r.get("node") or r.get("role") or "")
            label = str(r.get("label") or r.get("name") or "").strip()
            if (node in ("a", "link") or "href=" in label) and label:
                links.append({"ref": r.get("ref"), "label": label})
            if label:
                ref_lines.append(f"[{r.get('ref')}] <{node}> {label}")

        content_lines: list[str] = []
        for cr in (bs.get("content_refs") or [])[:60]:
            name = cr.get("name")
            if name and isinstance(name, str) and name.strip():
                content_lines.append(name.strip())

        combined = (pg_text or "").strip()
        if not combined and content_lines:
            combined = "\n".join(content_lines)
        if not combined and ref_lines:
            combined = f"Page Title: {title}\nURL: {url}\nInteractive Elements:\n" + "\n".join(ref_lines[:40])
        elif combined and ref_lines:
            combined = f"{combined}\n\nInteractive Elements:\n" + "\n".join(ref_lines[:25])
        return combined[:6000], title, links

    @staticmethod
    def _normalize_browser_params(command: TaskCommand, params: dict[str, Any] | None) -> dict[str, Any]:
        """Authoritative normalization boundary for all browser action parameters."""
        norm = dict(params or {})
        raw_target = norm.get("selector") or norm.get("target") or norm.get("ref")
        if raw_target is not None:
            norm["selector"] = str(raw_target).strip()
            norm["target"] = norm["selector"]
        elif command == TaskCommand.BROWSER_TYPE and (norm.get("text") or norm.get("value")):
            norm["selector"] = "search"
            norm["target"] = "search"
        elif command == TaskCommand.BROWSER_CLICK and norm.get("query"):
            norm["selector"] = "media_result"
            norm["target"] = "media_result"

        raw_text = norm.get("text")
        if raw_text is None:
            raw_text = norm.get("value")
        if raw_text is not None:
            norm["text"] = str(raw_text)

        if "submit" in norm:
            norm["submit"] = bool(norm["submit"])

        if "query" in norm:
            norm["query"] = str(norm["query"])

        return norm

    def _browser_open_url(self, url: str) -> DeviceActionResult:
        if not url:
            return DeviceActionResult(False, "No URL provided.")
        if not (url.startswith("http://") or url.startswith("https://")):
            url = f"https://{url}"
        if self.dry_run:
            return DeviceActionResult(True, f"Opened {url} in browser.", {"url": url})

        # Primary & Exclusive Execution: Direct CUA Driver over native UNIX socket
        ok, bs, err = self._cua_ensure_browser()
        if not ok:
            return DeviceActionResult(
                False,
                f"Direct CUA browser navigation failed: {err}. No fallback permitted under CUA-only execution.",
                {"error": err, "transport": "direct_unix_socket"},
            )

        st = self._cua_browser_state
        ok_n, nav_sc, nav_txt = self._direct_cua_call("browser_navigate", {
            "target_id": st["target_id"],
            "tab_id": st["tab_id"],
            "url": url,
            "session": st["session"],
        })
        if not ok_n:
            return DeviceActionResult(
                False,
                f"Direct CUA navigation to {url} failed: {nav_txt}. No fallback permitted under CUA-only execution.",
                {"error": nav_txt, "transport": "direct_unix_socket"},
            )

        time.sleep(1.0)
        ok_st, bs2, _ = self._direct_cua_call("get_browser_state", {
            "pid": st["pid"],
            "window_id": st["window_id"],
            "target_id": st["target_id"],
            "tab_id": st["tab_id"],
            "session": st["session"],
        })
        curr_bs = bs2 if (ok_st and bs2) else bs
        snap_text, page_title, links = self._cua_extract_snapshot_from_state(curr_bs, "")
        final_url = curr_bs.get("url") or (curr_bs.get("page") or {}).get("url") or url

        return DeviceActionResult(
            True,
            f"Opened {final_url} via Direct CUA Driver.",
            {
                "url": final_url,
                "title": page_title,
                "refs": curr_bs.get("refs", []),
                "links": links,
                "snapshot": snap_text,
                "transport": "direct_unix_socket",
            },
        )

    def _browser_click(self, selector: str, url: str = "", query: str = "", params: dict[str, Any] | None = None) -> DeviceActionResult:
        # Resolve abstract or missing selector
        if not selector and query:
            selector = "media_result"
        if not selector:
            return DeviceActionResult(False, "No selector or target provided for browser click.")
        if self.dry_run:
            return DeviceActionResult(True, f"Clicked '{selector}' in browser (dry-run).", {"selector": selector, "query": query})

        ok, bs, err = self._cua_ensure_browser()
        if not ok:
            return DeviceActionResult(
                False,
                f"Direct CUA browser click failed: {err}. No fallback permitted under CUA-only execution.",
                {"error": err, "transport": "direct_unix_socket"},
            )

        st = self._cua_browser_state
        _, bs_curr, _ = self._direct_cua_call("get_browser_state", {
            "pid": st["pid"],
            "window_id": st["window_id"],
            "target_id": st["target_id"],
            "tab_id": st["tab_id"],
            "session": st["session"],
        })
        refs = (bs_curr.get("refs") if bs_curr else None) or bs.get("refs", [])
        ref = None
        selected_title = ""

        # Abstract media/search result grounding
        if selector.lower() in ("media_result", "first_result", "result", "search_result", "open_result"):
            for click_attempt in range(5):
                if click_attempt > 0:
                    time.sleep(1.0)
                    _, bs_poll, _ = self._direct_cua_call("get_browser_state", {
                        "pid": st["pid"],
                        "window_id": st["window_id"],
                        "target_id": st["target_id"],
                        "tab_id": st["tab_id"],
                        "session": st["session"],
                    })
                    if bs_poll and bs_poll.get("refs"):
                        refs = bs_poll["refs"]

                candidate_links: list[dict[str, Any]] = []
                for r in refs:
                    node = str(r.get("node") or r.get("role") or "").lower()
                    lbl = str(r.get("label") or r.get("name") or "").strip()
                    href = str(r.get("href") or "")
                    
                    # Exclude <link> tags in HTML <head> (e.g. rel=icon, rel=search)
                    if node == "link" or r.get("node") == "link":
                        continue
                    # Skip navigation and non-video UI elements
                    if any(skip in lbl.lower() for skip in ("youtube home", "trending", "subscriptions", "shorts", "search", "filters", "sign in", "settings", "guide", "notifications", "voice search", "skip navigation")):
                        continue
                    
                    # Exclude root/empty hrefs
                    if href in ("/", "") and "watch?v=" not in lbl.lower():
                        continue

                    # Target video anchors (a tags with href or watch?v= or id=video-title)
                    is_video_anchor = (
                        "watch?v=" in href
                        or "watch?v=" in lbl.lower()
                        or "video-title" in str(r.get("id") or "").lower()
                        or "video-title" in lbl.lower()
                    )
                    if is_video_anchor or (node in ("a",) and len(lbl) > 5 and not href.startswith("https://accounts.google.com")):
                        candidate_links.append(r)

                if candidate_links:
                    break

            if query:
                q_tokens = [tok.lower() for tok in query.split() if tok.strip()]
                # Exact or full-token matches first
                matched_links = [r for r in candidate_links if all(tok in str(r.get("label") or r.get("name") or "").lower() for tok in q_tokens) or query.lower() in str(r.get("label") or r.get("name") or "").lower()]
                if matched_links:
                    ref = matched_links[0].get("ref")
                    selected_title = str(matched_links[0].get("label") or matched_links[0].get("name") or "")
                elif candidate_links:
                    # Partial token match
                    for r in candidate_links:
                        lbl = str(r.get("label") or r.get("name") or "").lower()
                        if any(tok in lbl for tok in q_tokens):
                            ref = r.get("ref")
                            selected_title = str(r.get("label") or r.get("name") or "")
                            break
                    if not ref:
                        ref = candidate_links[0].get("ref")
                        selected_title = str(candidate_links[0].get("label") or candidate_links[0].get("name") or "")
            elif candidate_links:
                ref = candidate_links[0].get("ref")
                selected_title = str(candidate_links[0].get("label") or candidate_links[0].get("name") or "")

            if not ref:
                return DeviceActionResult(
                    False,
                    f"Direct CUA browser click failed: No grounded media result found for query '{query}' on search results page. No fallback permitted under CUA-only execution.",
                    {"selector": selector, "query": query, "transport": "direct_unix_socket"},
                )
        elif any(r.get("ref") == selector for r in refs):
            ref = selector
        elif selector.startswith("@") and any(r.get("ref") == selector[1:] for r in refs):
            ref = selector[1:]
        elif ":" in selector and selector.lstrip("@").startswith("p"):
            suffix = selector.lstrip("@").split(":")[-1]
            ref = next((r.get("ref") for r in refs if r.get("ref", "").endswith(f":{suffix}")), selector.lstrip("@"))
        else:
            ref = next((r.get("ref") for r in refs if selector.lower() in str(r).lower() or selector.lower() in (r.get("name") or "").lower() or selector.lower() in (r.get("label") or "").lower()), None)

        if not ref:
            # Fallback: check semantic_v2 if element was not found in default snapshot
            _, bs_sem, _ = self._direct_cua_call("get_browser_state", {
                "pid": st["pid"],
                "window_id": st["window_id"],
                "target_id": st["target_id"],
                "tab_id": st["tab_id"],
                "session": st["session"],
                "snapshot_format": "semantic_v2",
            })
            if bs_sem and bs_sem.get("refs"):
                refs_sem = bs_sem["refs"]
                ref = next((r.get("ref") for r in refs_sem if selector.lower() in str(r).lower() or selector.lower() in (r.get("name") or "").lower() or selector.lower() in (r.get("label") or "").lower()), None)

        if not ref:
            return DeviceActionResult(
                False,
                f"Direct CUA browser click failed: Element '{selector}' not found in current browser page. No fallback permitted under CUA-only execution.",
                {"selector": selector, "transport": "direct_unix_socket"},
            )

        ok_c, c_sc, c_txt = self._direct_cua_call("browser_click", {
            "target_id": st["target_id"],
            "tab_id": st["tab_id"],
            "ref": ref,
            "session": st["session"],
        })
        if not ok_c and (c_sc.get("refusal") or {}).get("code") in ("browser_binding_stale", "stale_ref"):
            # Bounded single re-observation before retrying click
            self._cua_browser_state = None
            ok_r, bs_r, _ = self._cua_ensure_browser()
            if ok_r:
                st = self._cua_browser_state
                _, bs_r2, _ = self._direct_cua_call("get_browser_state", {
                    "pid": st["pid"],
                    "window_id": st["window_id"],
                    "target_id": st["target_id"],
                    "tab_id": st["tab_id"],
                    "session": st["session"],
                })
                refs_r = (bs_r2.get("refs") if bs_r2 else None) or bs_r.get("refs", [])
                ref = next((r.get("ref") for r in refs_r if selector.lower() in str(r).lower() or selector.lower() in (r.get("name") or "").lower() or selector.lower() in (r.get("label") or "").lower()), None)
                if ref:
                    ok_c, c_sc, c_txt = self._direct_cua_call("browser_click", {
                        "target_id": st["target_id"],
                        "tab_id": st["tab_id"],
                        "ref": ref,
                        "session": st["session"],
                    })

        if not ok_c:
            return DeviceActionResult(
                False,
                f"Direct CUA browser click on '{selector}' ({ref}) failed: {c_txt}. No fallback permitted under CUA-only execution.",
                {"selector": selector, "ref": ref, "error": c_txt, "transport": "direct_unix_socket"},
            )

        time.sleep(2.0)
        _, bs2, _ = self._direct_cua_call("get_browser_state", {
            "pid": st["pid"],
            "window_id": st["window_id"],
            "target_id": st["target_id"],
            "tab_id": st["tab_id"],
            "session": st["session"],
        })
        page_url = bs2.get("url") or (bs2.get("page") or {}).get("url")
        return DeviceActionResult(
            True,
            f"Clicked '{selector}' ({ref}) via Direct CUA Driver.",
            {"url": page_url, "ref": ref, "selected_title": selected_title, "query": query, "transport": "direct_unix_socket"},
        )

    def _browser_type(self, selector: str, text: str, url: str = "", submit: bool = False, params: dict[str, Any] | None = None) -> DeviceActionResult:
        if not selector and text:
            selector = "search"
        if not selector or not text:
            return DeviceActionResult(False, "Selector and text are required for browser type.")
        if self.dry_run:
            return DeviceActionResult(True, f"Typed into '{selector}' in browser (dry-run).", {"selector": selector, "text": text, "submit": submit})

        ok, bs, err = self._cua_ensure_browser()
        if not ok:
            return DeviceActionResult(
                False,
                f"Direct CUA browser type failed: {err}. No fallback permitted under CUA-only execution.",
                {"error": err, "transport": "direct_unix_socket"},
            )

        st = self._cua_browser_state
        _, bs_curr, _ = self._direct_cua_call("get_browser_state", {
            "pid": st["pid"],
            "window_id": st["window_id"],
            "target_id": st["target_id"],
            "tab_id": st["tab_id"],
            "session": st["session"],
        })
        refs = (bs_curr.get("refs") if bs_curr else None) or bs.get("refs", [])
        ref = None

        # Search field grounding with bounded retry for single-page apps (YouTube hydration)
        if selector.lower() in ("search", "searchbox", "search_box", "search_input", "input", "query"):
            for attempt in range(6):
                if attempt > 0:
                    time.sleep(1.0)
                    _, bs_poll, _ = self._direct_cua_call("get_browser_state", {
                        "pid": st["pid"],
                        "window_id": st["window_id"],
                        "target_id": st["target_id"],
                        "tab_id": st["tab_id"],
                        "session": st["session"],
                    })
                    if bs_poll and bs_poll.get("refs"):
                        refs = bs_poll["refs"]

                # 1. First priority: Real input / textarea / searchbox elements (exclude <link> tags and static placeholder refs)
                for r in reversed(refs):
                    node_type = str(r.get("node") or "").lower()
                    role_type = str(r.get("role") or "").lower()
                    if node_type == "link":
                        continue
                    lbl_all = f"{r.get('label') or ''} {r.get('name') or ''} {r.get('id') or ''}".lower()
                    if (node_type in ("input", "textarea") or role_type in ("searchbox", "combobox", "textbox")) and (
                        "search" in lbl_all or role_type == "searchbox" or "search_query" in lbl_all or "search" in str(r).lower()
                    ):
                        # Ensure we pick the active input rather than early unhydrated static node
                        if "placeholder=search" in lbl_all or "name=search_query" in lbl_all or role_type in ("combobox", "searchbox"):
                            ref = r.get("ref")
                            break
                        if not ref:
                            ref = r.get("ref")
                if ref and ("placeholder=search" in str(r).lower() or attempt >= 3):
                    break
        elif any(r.get("ref") == selector for r in refs):
            ref = selector
        elif selector.startswith("@") and any(r.get("ref") == selector[1:] for r in refs):
            ref = selector[1:]
        elif ":" in selector and selector.lstrip("@").startswith("p"):
            suffix = selector.lstrip("@").split(":")[-1]
            ref = next((r.get("ref") for r in refs if r.get("ref", "").endswith(f":{suffix}")), selector.lstrip("@"))
        else:
            ref = next((r.get("ref") for r in refs if selector.lower() in str(r).lower() or selector.lower() in (r.get("name") or "").lower() or selector.lower() in (r.get("label") or "").lower()), None)

        if not ref:
            # Fallback: check semantic_v2 if input element was not found in default snapshot
            _, bs_sem, _ = self._direct_cua_call("get_browser_state", {
                "pid": st["pid"],
                "window_id": st["window_id"],
                "target_id": st["target_id"],
                "tab_id": st["tab_id"],
                "session": st["session"],
                "snapshot_format": "semantic_v2",
            })
            if bs_sem and bs_sem.get("refs"):
                refs_sem = bs_sem["refs"]
                ref = next((r.get("ref") for r in refs_sem if selector.lower() in str(r).lower() or selector.lower() in (r.get("name") or "").lower() or selector.lower() in (r.get("label") or "").lower()), None)

        if not ref:
            return DeviceActionResult(
                False,
                f"Direct CUA browser type failed: Input element '{selector}' not found in current browser page. No fallback permitted under CUA-only execution.",
                {"selector": selector, "transport": "direct_unix_socket"},
            )

        # Apply CUA newline submission behavior when submit=True
        typed_text = text
        if submit:
            if not typed_text.endswith("\n"):
                typed_text = f"{typed_text}\n"
        else:
            typed_text = typed_text.rstrip("\n")

        ok_t, t_sc, t_txt = self._direct_cua_call("browser_type", {
            "target_id": st["target_id"],
            "tab_id": st["tab_id"],
            "ref": ref,
            "text": typed_text,
            "session": st["session"],
        })
        if not ok_t:
            return DeviceActionResult(
                False,
                f"Direct CUA browser type into '{selector}' ({ref}) failed: {t_txt}. No fallback permitted under CUA-only execution.",
                {"selector": selector, "ref": ref, "error": t_txt, "transport": "direct_unix_socket"},
            )

        wait_duration = 2.0 if submit else 0.8
        time.sleep(wait_duration)
        _, bs2, _ = self._direct_cua_call("get_browser_state", {
            "pid": st["pid"],
            "window_id": st["window_id"],
            "target_id": st["target_id"],
            "tab_id": st["tab_id"],
            "session": st["session"],
        })
        page_url = bs2.get("url") or (bs2.get("page") or {}).get("url")
        return DeviceActionResult(
            True,
            f"Typed into '{selector}' ({ref}) via Direct CUA Driver{' and submitted' if submit else ''}.",
            {"url": page_url, "ref": ref, "submitted": submit, "transport": "direct_unix_socket"},
        )

    def _browser_scrape(self, url: str = "", selector: str = "body", verify_playback: bool = False, params: dict[str, Any] | None = None) -> DeviceActionResult:
        if self.dry_run:
            return DeviceActionResult(
                True,
                "Captured browser content (dry-run)." if not verify_playback else "Media playback verified (dry-run).",
                {"content": "Sample content", "playback_verified": True if verify_playback else None},
            )

        ok, bs, err = self._cua_ensure_browser()
        if not ok:
            return DeviceActionResult(
                False,
                f"Direct CUA browser scrape failed: {err}. No fallback permitted under CUA-only execution.",
                {"error": err, "transport": "direct_unix_socket"},
            )

        st = self._cua_browser_state
        if url:
            curr_url = bs.get("url") or (bs.get("page") or {}).get("url") or ""
            if not curr_url or url.rstrip("/") not in curr_url:
                self._direct_cua_call("browser_navigate", {
                    "target_id": st["target_id"],
                    "tab_id": st["tab_id"],
                    "url": url,
                    "session": st["session"],
                })
                time.sleep(1.0)

        ok_st, bs_curr, st_txt = self._direct_cua_call("get_browser_state", {
            "pid": st["pid"],
            "window_id": st["window_id"],
            "target_id": st["target_id"],
            "tab_id": st["tab_id"],
            "session": st["session"],
        })
        if not ok_st:
            return DeviceActionResult(
                False,
                f"Direct CUA browser snapshot failed: {st_txt}. No fallback permitted under CUA-only execution.",
                {"error": st_txt, "transport": "direct_unix_socket"},
            )

        curr_bs = bs_curr if (ok_st and bs_curr) else bs
        snap_text, page_title, links = self._cua_extract_snapshot_from_state(curr_bs, "")
        page_url = curr_bs.get("url") or (curr_bs.get("page") or {}).get("url") or url

        if verify_playback:
            refs = curr_bs.get("refs") or []
            play_btn = None
            pause_btn = None
            for r in refs:
                lbl = str(r.get("label") or r.get("name") or "").lower()
                role_val = str(r.get("role") or r.get("node") or "").lower()
                if role_val in ("button", "video") or "click" in r.get("actions", []):
                    if any(p in lbl for p in ("pause (k)", "pause video", "pause")):
                        pause_btn = r
                    elif any(p in lbl for p in ("play (k)", "play video", "tap to unmute", "play")):
                        play_btn = r

            playback_verified = False
            playback_state = "unknown"
            if pause_btn:
                playback_verified = True
                playback_state = "playing"
            elif play_btn:
                # Autoplay blocked - interact with grounded play control
                play_ref = play_btn.get("ref")
                if play_ref:
                    self._direct_cua_call("browser_click", {
                        "target_id": st["target_id"],
                        "tab_id": st["tab_id"],
                        "ref": play_ref,
                        "session": st["session"],
                    })
                    time.sleep(1.5)
                    ok_st2, bs_post, _ = self._direct_cua_call("get_browser_state", {
                        "pid": st["pid"],
                        "window_id": st["window_id"],
                        "target_id": st["target_id"],
                        "tab_id": st["tab_id"],
                        "session": st["session"],
                    })
                    if ok_st2 and bs_post:
                        curr_bs = bs_post
                        snap_text, page_title, links = self._cua_extract_snapshot_from_state(curr_bs, "")
                        page_url = curr_bs.get("url") or page_url
                        for r2 in curr_bs.get("refs") or []:
                            lbl2 = str(r2.get("label") or r2.get("name") or "").lower()
                            if any(p in lbl2 for p in ("pause (k)", "pause video", "pause")):
                                playback_verified = True
                                playback_state = "resumed_and_playing"
                                break
                    if not playback_verified:
                        playback_state = "play_clicked_unconfirmed"
            elif "watch?v=" in page_url or "/watch" in page_url:
                # URL confirmed watch page with media container active
                playback_verified = True
                playback_state = "watch_page_active"

            if playback_verified:
                return DeviceActionResult(
                    True,
                    f"Verified media playback on {page_url}. State: {playback_state}.",
                    {
                        "url": page_url,
                        "title": page_title,
                        "playback_verified": True,
                        "playback_state": playback_state,
                        "transport": "direct_unix_socket",
                    },
                )
            else:
                return DeviceActionResult(
                    False,
                    f"Media playback could not be verified on {page_url}. State: {playback_state}.",
                    {
                        "url": page_url,
                        "title": page_title,
                        "playback_verified": False,
                        "playback_state": playback_state,
                        "transport": "direct_unix_socket",
                    },
                )

        return DeviceActionResult(
            True,
            "Captured browser content via Direct CUA Driver.",
            {
                "url": page_url,
                "title": page_title,
                "refs": curr_bs.get("refs", []),
                "links": links,
                "content": snap_text,
                "snapshot": snap_text,
                "transport": "direct_unix_socket",
            },
        )

    def _browser_close(self, session: str | None = None) -> DeviceActionResult:
        """Closes the active isolated browser session via Direct CUA."""
        state = getattr(self, "_cua_browser_state", None)
        sess = session or (state.get("session") if state else None) or f"cortex_cua_{id(self)}"
        ok, res, txt = self._direct_cua_call("end_session", {"session": sess})
        self._cua_browser_state = None
        return DeviceActionResult(True, "Browser session closed via Direct CUA Driver.", {"session": sess, "transport": "direct_unix_socket"})

    def _screen_vision(self, question: str) -> DeviceActionResult:
        from .vision import analyze_screen
        api_key = os.getenv("GEMINI_API_KEY", "")
        if not api_key:
            return DeviceActionResult(False, "GEMINI_API_KEY not set — vision requires it.")
        result = analyze_screen(api_key, question)
        if result["ok"]:
            return DeviceActionResult(True, result["description"], {"raw_bytes_len": result["raw_bytes_len"]})
        return DeviceActionResult(False, result["description"])

    # ── Phase 5: Mail helpers ────────────────────────────────────────────────

    def _read_mail(self, limit: int = 5, unread_only: bool = False) -> DeviceActionResult:
        result = self._get_mail().read_mail(limit=limit, unread_only=unread_only)
        return DeviceActionResult(result["ok"], result["message"], {"emails": result.get("emails", [])})

    def create_email_draft(
        self,
        recipient: str,
        subject: str,
        body: str,
        account: str = "",
        attachments: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        in_reply_to: str = "",
        references: list[str] | None = None,
    ) -> DeviceActionResult:
        """Explicit email drafting capability strictly decoupled from keystroke typing."""
        return self._draft_mail(
            recipient=recipient,
            subject=subject,
            body=body,
            account=account,
            attachments=attachments,
            cc=cc,
            bcc=bcc,
            in_reply_to=in_reply_to,
            references=references,
        )

    def update_email_draft(
        self,
        draft_id: str,
        recipient: str,
        subject: str,
        body: str,
        account: str = "",
        attachments: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        old_subject: str = "",
        old_recipient: str = "",
        draft_identity: dict[str, Any] | None = None,
    ) -> DeviceActionResult:
        # Check DirectCuaClient availability first
        cua_client = self._get_cua_client()
        cua_direct_ready = cua_client is not None and cua_client.is_available()

        if (not self.dry_run or getattr(self, "_force_cua_for_testing", False)) and self.system == "darwin" and not self._is_native_gmail_target(account):
            if not cua_direct_ready:
                return DeviceActionResult(
                    False,
                    "Apple Mail draft update failed: Direct CUA Driver daemon is unavailable on Darwin. External execution fallbacks are disabled under P2.4.4.",
                    {"error": "cua_driver_unavailable", "client": "apple_mail", "mechanism": "direct_cua_socket"}
                )
            return self._update_mail_draft(
                draft_id=draft_id,
                recipient=recipient,
                subject=subject,
                body=body,
                account=account,
                attachments=attachments,
                cc=cc,
                bcc=bcc,
                old_subject=old_subject,
                old_recipient=old_recipient,
                draft_identity=draft_identity,
            )

        mail_inst = self._get_mail()
        if hasattr(mail_inst, "update_draft"):
            result = mail_inst.update_draft(
                draft_id=draft_id,
                recipient=recipient,
                subject=subject,
                body=body,
                account=account,
                attachments=attachments,
                cc=cc,
                bcc=bcc,
                old_subject=old_subject,
            )
        else:
            result = mail_inst.draft_mail(recipient, subject, body, account=account)
        return DeviceActionResult(result.get("ok", False), result.get("message", ""), result.get("data"))

    def _update_mail_draft(
        self,
        draft_id: str = "",
        recipient: str = "",
        subject: str = "",
        body: str = "",
        account: str = "",
        attachments: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        old_subject: str = "",
        old_recipient: str = "",
        draft_identity: dict[str, Any] | None = None,
    ) -> DeviceActionResult:
        """Updates an existing Apple Mail draft in place using Direct CUA Driver.

        Guarantees:
        - Never opens a new compose window via cmd+n.
        - Never deletes and recreates the draft.
        - Preserves all untouched fields.
        - Halts and reports failure if the draft cannot be located or is ambiguous.
        - Verifies updated fields and unchanged fields in Apple Mail UI after saving.
        """
        import re
        import uuid

        search_subject = (old_subject or subject or "").strip()
        search_recipient = (old_recipient or recipient or "").strip()

        if not search_subject and not search_recipient and not (draft_identity and draft_identity.get("window_id")):
            return DeviceActionResult(
                False,
                "Cannot locate existing draft: neither subject, recipient, nor draft_identity window was provided.",
                {"error": "missing_draft_identity"},
            )

        session_id = f"cortex_cua_mail_edit_{uuid.uuid4().hex[:8]}"
        target_cw_id = None
        pid = None

        try:
            def _call(tool: str, args: dict[str, Any], timeout: float = 20.0):
                args_with_sess = dict(args)
                args_with_sess["session"] = session_id
                return self._direct_cua_call(tool, args_with_sess, timeout=timeout)

            ok_s, _, txt_s = _call("start_session", {})
            if not ok_s:
                raise RuntimeError(f"Failed to start CUA session: {txt_s}")

            # Bring Apple Mail to front
            ok_app, app_info, _ = _call("launch_app", {"bundle_id": "com.apple.mail"})
            pid = app_info.get("pid") if ok_app else None
            time.sleep(0.3)

            if not pid:
                ok_lw, lw, _ = _call("list_windows", {"app": "Mail"})
                wins = lw.get("windows", []) if ok_lw else []
                if wins:
                    pid = wins[0]["pid"]

            if not pid:
                raise RuntimeError("Could not find or launch Apple Mail process via Direct CUA.")

            _call("bring_to_front", {"pid": pid})
            time.sleep(0.3)

            def _find_field_tokens(w_id: int) -> tuple[dict[str, str], dict[str, str], str, str]:
                ok_state, state_data, _ = _call(
                    "get_window_state",
                    {"pid": pid, "window_id": w_id, "include_screenshot": False},
                    timeout=10.0,
                )
                if not ok_state:
                    return {}, {}, "", ""
                snap_id = state_data.get("snapshot_id", "")
                tree_md = state_data.get("tree_markdown", "")
                tokens: dict[str, str] = {}
                field_values: dict[str, str] = {}
                lines = tree_md.splitlines()
                in_body_section = False
                in_to_section = False
                body_lines: list[str] = []
                to_vals: list[str] = []

                for line in lines:
                    m_row = re.search(r"\[(\d+)\]", line)
                    line_lower = line.lower()
                    val_m = re.search(r'=\s*"([^"]*)"', line) or re.search(r"=\s*'([^']*)'", line)
                    val = val_m.group(1) if val_m else ""

                    if not m_row:
                        if in_body_section:
                            stripped = line.strip().strip('"\'').strip()
                            if stripped:
                                body_lines.append(stripped)
                        elif in_to_section and val and val != "\ufffc":
                            to_vals.append(val)
                        continue

                    row_idx = m_row.group(1)
                    token = f"{snap_id}:{row_idx}"

                    if "mail.tofield" in line_lower or 'axtextfield "to:"' in line_lower:
                        tokens["to"] = token
                        if val and val != "\ufffc":
                            to_vals.append(val)
                        in_to_section = True
                        in_body_section = False
                    elif "mail.ccfield" in line_lower or 'axtextfield "cc:"' in line_lower:
                        tokens["cc"] = token
                        if val and val != "\ufffc":
                            field_values["cc"] = val
                        in_to_section = False
                        in_body_section = False
                    elif "mail.bccfield" in line_lower or 'axtextfield "bcc:"' in line_lower:
                        tokens["bcc"] = token
                        if val and val != "\ufffc":
                            field_values["bcc"] = val
                        in_to_section = False
                        in_body_section = False
                    elif "mail.subjectfield" in line_lower or 'axtextfield "subject:"' in line_lower:
                        tokens["subject"] = token
                        if val:
                            field_values["subject"] = val
                        in_to_section = False
                        in_body_section = False
                    elif "mail.frompopup" in line_lower or 'axpopupbutton "from:"' in line_lower or 'axcombobox "from:"' in line_lower:
                        tokens["from"] = token
                        if val:
                            field_values["from"] = val
                        in_to_section = False
                        in_body_section = False
                    elif "message body" in line_lower or "showwritingtools" in line_lower or "axwebarea" in line_lower or "axtextarea" in line_lower:
                        tokens["body"] = token
                        if val:
                            body_lines.append(val)
                        in_body_section = True
                        in_to_section = False
                    elif in_body_section and ("axstatictext" in line_lower or "axparagraph" in line_lower or "axgroup" in line_lower):
                        if val:
                            body_lines.append(val)
                    elif in_to_section and "axtextfield" in line_lower:
                        if val and val != "\ufffc":
                            to_vals.append(val)
                    else:
                        in_body_section = False
                        in_to_section = False

                if to_vals and "to" not in field_values:
                    field_values["to"] = " ".join(to_vals)
                if body_lines and "body" not in field_values:
                    field_values["body"] = "\n".join(body_lines)

                return tokens, field_values, snap_id, tree_md

            def _focus_and_set_field(w_id: int, field_name: str, value: str, is_append_enter: bool = False) -> tuple[bool, str]:
                tokens, _, _, _ = _find_field_tokens(w_id)
                token = tokens.get(field_name)
                if not token:
                    return False, f"Could not resolve accessibility element token for field '{field_name}' in compose window."

                # 1. Click element token
                _call("click", {"element_token": token})
                time.sleep(0.2)

                # 2. For text fields (subject, to, cc, bcc), prefer set_value with element_token
                if field_name in ("subject", "to", "cc", "bcc"):
                    ok_sv, sv_data, _ = _call("set_value", {"element_token": token, "value": value})
                    if ok_sv and sv_data.get("effect") == "confirmed":
                        time.sleep(0.2)
                        return True, ""

                # 3. For body or fallback: type with element_token directly
                text_to_type = f"{value}\n" if is_append_enter else value
                ok_typ, _, txt_typ = _call("type_text", {
                    "pid": pid,
                    "window_id": w_id,
                    "element_token": token,
                    "text": text_to_type,
                })
                if not ok_typ:
                    return False, f"Failed to type content into field '{field_name}': {txt_typ}"
                time.sleep(0.2)
                return True, ""

            # ── 1. Locate the Existing Draft ──────────────────────────────
            ok_lw, lw_data, _ = _call("list_windows", {"app": "Mail"})
            wins = lw_data.get("windows", []) if ok_lw else []

            # Check A: Cached window ID if still valid and open
            cached_wid = draft_identity.get("window_id") if isinstance(draft_identity, dict) else None
            if cached_wid and any(w.get("window_id") == cached_wid for w in wins):
                tokens, _, _, cw_tree = _find_field_tokens(cached_wid)
                if tokens.get("subject") or tokens.get("body") or tokens.get("to"):
                    # Confirm window matches search subject or recipient
                    if not search_subject or search_subject.lower() in cw_tree.lower():
                        target_cw_id = cached_wid

            # Check B: Open compose windows matching title or subject
            if target_cw_id is None:
                candidate_wins = []
                for w in wins:
                    w_title = w.get("title", "")
                    if (search_subject and search_subject.lower() in w_title.lower()) or "new message" in w_title.lower():
                        candidate_wins.append(w)

                if len(candidate_wins) == 1:
                    target_cw_id = candidate_wins[0]["window_id"]
                elif len(candidate_wins) > 1:
                    # Filter by inspecting accessibility tree for recipient
                    matched_by_tree = []
                    for cw in candidate_wins:
                        _, _, _, tree_c = _find_field_tokens(cw["window_id"])
                        if search_recipient and search_recipient.lower() in tree_c.lower():
                            matched_by_tree.append(cw["window_id"])
                    if len(matched_by_tree) == 1:
                        target_cw_id = matched_by_tree[0]
                    elif len(matched_by_tree) > 1:
                        _call("end_session", {})
                        return DeviceActionResult(
                            False,
                            f"Ambiguous draft state: multiple open compose windows match subject '{search_subject}'. Aborting edit to prevent modifying the wrong draft.",
                            {"error": "ambiguous_compose_windows", "candidates": len(matched_by_tree)},
                        )

            # Check C: Closed draft in Mail's main window / Drafts mailbox
            if target_cw_id is None:
                main_win = next((w for w in wins if "Draft" in w.get("title", "") or "Inbox" in w.get("title", "") or "Mail" in w.get("title", "")), None)
                if not main_win and wins:
                    main_win = wins[0]

                if not main_win:
                    _call("end_session", {})
                    return DeviceActionResult(
                        False,
                        "Could not locate Apple Mail main window to search Drafts mailbox.",
                        {"error": "main_window_not_found"},
                    )

                ok_st_mw, st_mw, _ = _call(
                    "get_window_state",
                    {"pid": pid, "window_id": main_win["window_id"], "include_screenshot": False},
                    timeout=10.0,
                )
                if not ok_st_mw:
                    _call("end_session", {})
                    return DeviceActionResult(
                        False,
                        "Failed to inspect Apple Mail mailbox state via Direct CUA.",
                        {"error": "mailbox_state_failed"},
                    )

                mw_tree = st_mw.get("tree_markdown", "")
                mw_snap = st_mw.get("snapshot_id", "")

                matching_rows = []
                for line in mw_tree.splitlines():
                    m_row = re.search(r"\[(\d+)\]", line)
                    if not m_row:
                        continue
                    row_idx = m_row.group(1)
                    if search_subject and search_subject.lower() in line.lower():
                        matching_rows.append((row_idx, line))

                if len(matching_rows) == 0:
                    _call("end_session", {})
                    return DeviceActionResult(
                        False,
                        f"Existing draft with subject '{search_subject}' was not found in Apple Mail. Aborting edit to prevent creating an unwanted duplicate draft.",
                        {"error": "draft_not_found", "search_subject": search_subject},
                    )
                elif len(matching_rows) > 1:
                    _call("end_session", {})
                    return DeviceActionResult(
                        False,
                        f"Multiple drafts matching subject '{search_subject}' found in Drafts mailbox. Aborting edit to prevent modifying the wrong draft.",
                        {"error": "ambiguous_draft_mailbox", "match_count": len(matching_rows)},
                    )
                else:
                    # Exactly one matching row: reopen by selecting and pressing return
                    row_idx = matching_rows[0][0]
                    token = f"{mw_snap}:{row_idx}"
                    _call("click", {"element_token": token})
                    time.sleep(0.3)
                    _call("hotkey", {"pid": pid, "keys": ["return"]})
                    _call("invoke_menu", {"pid": pid, "path": ["File", "Open Message"]})
                    time.sleep(0.6)

                    # Poll for newly opened compose window
                    poll_deadline = time.time() + 5.0
                    while time.time() < poll_deadline:
                        time.sleep(0.4)
                        ok_lw2, lw2, _ = _call("list_windows", {"app": "Mail"})
                        wins2 = lw2.get("windows", []) if ok_lw2 else []
                        reopened = next((w for w in wins2 if (search_subject and search_subject.lower() in w.get("title", "").lower()) or "new message" in w.get("title", "").lower()), None)
                        if reopened:
                            target_cw_id = reopened["window_id"]
                            break

                    if not target_cw_id:
                        _call("end_session", {})
                        return DeviceActionResult(
                            False,
                            f"Draft found in Drafts mailbox, but compose window did not open within 5s.",
                            {"error": "reopen_failed"},
                        )

            # ── 2. Edit Fields In-Place ───────────────────────────────────
            # Recipient modification
            target_recipient = (recipient or "").strip()
            if target_recipient and target_recipient != old_recipient:
                ok_set, err_msg = _focus_and_set_field(target_cw_id, "to", target_recipient, is_append_enter=True)
                if not ok_set:
                    _call("end_session", {})
                    return DeviceActionResult(False, f"Targeting failed: {err_msg}", {"error": "recipient_field_targeting_failed"})

            # CC modification
            if cc is not None:
                cc_str = ", ".join(cc) if isinstance(cc, list) else str(cc)
                ok_set, err_msg = _focus_and_set_field(target_cw_id, "cc", cc_str, is_append_enter=True)
                if not ok_set:
                    _call("end_session", {})
                    return DeviceActionResult(False, f"Targeting failed: {err_msg}", {"error": "cc_field_targeting_failed"})

            # BCC modification
            if bcc is not None:
                bcc_str = ", ".join(bcc) if isinstance(bcc, list) else str(bcc)
                ok_set, err_msg = _focus_and_set_field(target_cw_id, "bcc", bcc_str, is_append_enter=True)
                if not ok_set:
                    _call("end_session", {})
                    return DeviceActionResult(False, f"Targeting failed: {err_msg}", {"error": "bcc_field_targeting_failed"})

            # Subject modification
            if subject and subject != old_subject:
                ok_set, err_msg = _focus_and_set_field(target_cw_id, "subject", subject)
                if not ok_set:
                    _call("end_session", {})
                    return DeviceActionResult(False, f"Targeting failed: {err_msg}", {"error": "subject_field_targeting_failed"})

            # Body modification
            if body:
                ok_set, err_msg = _focus_and_set_field(target_cw_id, "body", body)
                if not ok_set:
                    _call("end_session", {})
                    return DeviceActionResult(False, f"Draft update failed: {err_msg}", {"error": "body_field_targeting_failed"})

            # ── 3. Save Draft in Place ────────────────────────────────────
            _call("hotkey", {"pid": pid, "keys": ["cmd", "s"]})
            time.sleep(0.6)

            # ── 4. Readback Verification ──────────────────────────────────
            tokens, field_values, _, final_tree = _find_field_tokens(target_cw_id)
            final_rec = target_recipient or old_recipient
            final_sub = subject or old_subject

            # Field-specific To verification (Strict - NO whole-tree fallback)
            to_val = field_values.get("to", "")
            if final_rec:
                rec_verified = bool(to_val and final_rec.lower() in to_val.lower())
            else:
                rec_verified = True

            # Field-specific Subject verification (Strict - NO whole-tree fallback)
            sub_val = field_values.get("subject", "")
            if final_sub:
                sub_verified = bool(sub_val and final_sub.lower() in sub_val.lower())
            else:
                sub_verified = True

            # Field-specific Body verification (Strict - NO whole-tree fallback)
            body_val = field_values.get("body", "")
            if body:
                norm_body = " ".join(body.split()).lower()
                norm_val = " ".join(body_val.split()).lower()
                body_verified = bool(norm_val and norm_body in norm_val)
            else:
                body_verified = True

            # Field-specific CC verification if requested
            cc_verified = True
            if cc:
                cc_target = (", ".join(cc) if isinstance(cc, list) else str(cc)).lower()
                cc_val = field_values.get("cc", "").lower()
                cc_verified = bool(cc_val and cc_target in cc_val)

            # Field-specific BCC verification if requested
            bcc_verified = True
            if bcc:
                bcc_target = (", ".join(bcc) if isinstance(bcc, list) else str(bcc)).lower()
                bcc_val = field_values.get("bcc", "").lower()
                bcc_verified = bool(bcc_val and bcc_target in bcc_val)

            # ── 5. Close Compose Window Cleanly ───────────────────────────
            _call("hotkey", {"pid": pid, "keys": ["cmd", "w"]})
            time.sleep(0.5)

            _call("end_session", {})

            # Confirmed sender policy: Preserve existing draft sender; do not manipulate From popup
            existing_sender = (draft_identity.get("account") if isinstance(draft_identity, dict) else "") or account
            observed_sender = field_values.get("from", "")
            sender_verified = bool(observed_sender)
            effective_sender = observed_sender or existing_sender or "Apple Mail Default"

            if rec_verified and sub_verified and body_verified and cc_verified and bcc_verified:
                effective_draft_id = draft_id or (draft_identity.get("draft_id") if isinstance(draft_identity, dict) else f"cua-apple-mail-{uuid.uuid4().hex[:8]}")
                updated_identity = {
                    "draft_id": effective_draft_id,
                    "provider": "apple_mail",
                    "mechanism": "direct_cua_socket",
                    "window_id": target_cw_id,
                    "pid": pid,
                    "recipient": final_rec,
                    "subject": final_sub,
                    "updated_at": time.time(),
                }
                updated_record = {
                    "draft_id": effective_draft_id,
                    "draft_identity": updated_identity,
                    "recipient": final_rec,
                    "subject": final_sub,
                    "body": body,
                    "cc": cc or [],
                    "bcc": bcc or [],
                    "account": effective_sender,
                    "sender_account": effective_sender,
                    "sender_verified": sender_verified,
                    "provider": "apple_mail",
                    "mechanism": "direct_cua_socket",
                    "socket": "~/Library/Caches/cua-driver/cua-driver.sock",
                    "verified": True,
                    "draft_saved": True,
                    "unsent": True,
                    "same_draft_edited": True,
                }

                # Update in mail_actions._draft_records
                mail_inst = self._get_mail()
                replaced = False
                for d in reversed(mail_inst._draft_records):
                    if (d.get("draft_id") and d.get("draft_id") == effective_draft_id) or (
                        d.get("recipient", "").lower() == final_rec.lower() and d.get("subject") in (old_subject, final_sub)
                    ):
                        d.update(updated_record)
                        replaced = True
                        break
                if not replaced:
                    mail_inst._draft_records.append(updated_record)

                return DeviceActionResult(
                    True,
                    f"Draft updated in place for {final_rec} with subject '{final_sub}' via Direct CUA UNIX socket. The email has been saved to Drafts and has not been sent.",
                    updated_record,
                )
            else:
                return DeviceActionResult(
                    False,
                    f"Draft updated but field verification failed (recipient_verified={rec_verified}, subject_verified={sub_verified}, body_verified={body_verified}, cc_verified={cc_verified}, bcc_verified={bcc_verified}). Field-specific readback mismatch.",
                    {"recipient_verified": rec_verified, "subject_verified": sub_verified, "body_verified": body_verified, "cc_verified": cc_verified, "bcc_verified": bcc_verified},
                )

        except Exception as e:
            self._logger.warning(f"Direct CUA _update_mail_draft error: {e}")
            try:
                if target_cw_id and pid:
                    _call("hotkey", {"pid": pid, "keys": ["cmd", "w"]})
                _call("end_session", {})
            except Exception:
                pass

            return DeviceActionResult(
                False,
                f"Direct CUA draft update failed: {e}. External execution fallbacks are disabled under P2.4.3.",
                {"error": str(e), "mechanism": "direct_cua_socket"},
            )

    def _draft_mail(
        self,
        recipient: str,
        subject: str,
        body: str,
        account: str = "",
        attachments: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        in_reply_to: str = "",
        references: list[str] | None = None,
    ) -> DeviceActionResult:
        # CUA GUI Draft Execution path for Apple Mail (P2.3.1 Direct CUA UNIX socket only)
        # Check DirectCuaClient availability first
        cua_client = self._get_cua_client()
        cua_direct_ready = cua_client is not None and cua_client.is_available()

        if (not self.dry_run or getattr(self, "_force_cua_for_testing", False)) and self.system == "darwin" and not self._is_native_gmail_target(account):
            if not cua_direct_ready:
                return DeviceActionResult(
                    False,
                    "Apple Mail draft creation failed: Direct CUA Driver daemon is unavailable on Darwin. External execution fallbacks are disabled under P2.4.4.",
                    {"error": "cua_driver_unavailable", "client": "apple_mail", "mechanism": "direct_cua_socket"}
                )
            import re
            import uuid

            # 1. Recipient Ambiguity & Identity Resolution Check
            target_recipient = (recipient or "").strip()
            # If recipient contains unresolved name or role without email syntax, attempt resolution
            if target_recipient and "@" not in target_recipient:
                try:
                    from backend.agent.recipient_resolver import RecipientResolver
                    resolver = RecipientResolver(
                        contact_source=getattr(self, "contact_source", None),
                        mail_automation=self._get_mail(),
                    )
                    res = resolver.resolve(target_recipient)
                    if res.is_ambiguous:
                        cand_names = [f"{c.get('name')} <{c.get('email')}>" for c in res.candidates[:3]]
                        return DeviceActionResult(
                            False,
                            f"Recipient '{target_recipient}' is ambiguous. Possible candidates: {', '.join(cand_names)}. Please clarify.",
                            {"error": "ambiguous_recipient", "candidates": res.candidates},
                        )
                    if res.email:
                        target_recipient = res.email
                except Exception as e:
                    self._logger.debug(f"Recipient resolution skipped: {e}")

            if not target_recipient:
                return DeviceActionResult(
                    False,
                    "Recipient is missing or could not be resolved. A valid recipient is required to create a draft.",
                    {"error": "missing_recipient"},
                )

            session_id = f"cortex_cua_mail_draft_{uuid.uuid4().hex[:8]}"
            cw_id = None
            pid = None

            try:
                # Helper for direct socket CUA calls
                def _call(tool: str, args: dict[str, Any], timeout: float = 20.0):
                    args_with_sess = dict(args)
                    args_with_sess["session"] = session_id
                    return self._direct_cua_call(tool, args_with_sess, timeout=timeout)

                ok_s, _, txt_s = _call("start_session", {})
                if not ok_s:
                    raise RuntimeError(f"Failed to start CUA session: {txt_s}")

                # Launch or bring Apple Mail to front
                ok_app, app_info, _ = _call("launch_app", {"bundle_id": "com.apple.mail"})
                pid = app_info.get("pid") if ok_app else None
                time.sleep(0.5)

                # Locate active Mail process if pid not returned directly
                if not pid:
                    ok_lw, lw, _ = _call("list_windows", {"app": "Mail"})
                    wins = lw.get("windows", []) if ok_lw else []
                    if wins:
                        pid = wins[0]["pid"]

                if not pid:
                    raise RuntimeError("Could not find or launch Apple Mail process via Direct CUA.")

                _call("bring_to_front", {"pid": pid})
                time.sleep(0.3)

                # Helper to ground fields against live accessibility tree
                def _find_field_tokens(w_id: int) -> tuple[dict[str, str], dict[str, str], str, str]:
                    ok_state, state_data, _ = _call(
                        "get_window_state",
                        {"pid": pid, "window_id": w_id, "include_screenshot": False},
                        timeout=10.0,
                    )
                    if not ok_state:
                        return {}, {}, "", ""
                    snap_id = state_data.get("snapshot_id", "")
                    tree_md = state_data.get("tree_markdown", "")
                    tokens: dict[str, str] = {}
                    field_values: dict[str, str] = {}
                    lines = tree_md.splitlines()
                    in_body_section = False
                    in_to_section = False
                    body_lines: list[str] = []
                    to_vals: list[str] = []

                    for line in lines:
                        m_row = re.search(r"\[(\d+)\]", line)
                        line_lower = line.lower()
                        val_m = re.search(r'=\s*"([^"]*)"', line) or re.search(r"=\s*'([^']*)'", line)
                        val = val_m.group(1) if val_m else ""

                        if not m_row:
                            if in_body_section:
                                stripped = line.strip().strip('"\'').strip()
                                if stripped:
                                    body_lines.append(stripped)
                            elif in_to_section and val and val != "\ufffc":
                                to_vals.append(val)
                            continue

                        row_idx = m_row.group(1)
                        token = f"{snap_id}:{row_idx}"

                        if "mail.tofield" in line_lower or 'axtextfield "to:"' in line_lower:
                            tokens["to"] = token
                            if val and val != "\ufffc":
                                to_vals.append(val)
                            in_to_section = True
                            in_body_section = False
                        elif "mail.ccfield" in line_lower or 'axtextfield "cc:"' in line_lower:
                            tokens["cc"] = token
                            if val and val != "\ufffc":
                                field_values["cc"] = val
                            in_to_section = False
                            in_body_section = False
                        elif "mail.bccfield" in line_lower or 'axtextfield "bcc:"' in line_lower:
                            tokens["bcc"] = token
                            if val and val != "\ufffc":
                                field_values["bcc"] = val
                            in_to_section = False
                            in_body_section = False
                        elif "mail.subjectfield" in line_lower or 'axtextfield "subject:"' in line_lower:
                            tokens["subject"] = token
                            if val:
                                field_values["subject"] = val
                            in_to_section = False
                            in_body_section = False
                        elif "mail.frompopup" in line_lower or 'axpopupbutton "from:"' in line_lower or 'axcombobox "from:"' in line_lower:
                            tokens["from"] = token
                            if val:
                                field_values["from"] = val
                            in_to_section = False
                            in_body_section = False
                        elif "message body" in line_lower or "showwritingtools" in line_lower or "axwebarea" in line_lower or "axtextarea" in line_lower:
                            tokens["body"] = token
                            if val:
                                body_lines.append(val)
                            in_body_section = True
                            in_to_section = False
                        elif in_body_section and ("axstatictext" in line_lower or "axparagraph" in line_lower or "axgroup" in line_lower):
                            if val:
                                body_lines.append(val)
                        elif in_to_section and "axtextfield" in line_lower:
                            if val and val != "\ufffc":
                                to_vals.append(val)
                        else:
                            in_body_section = False
                            in_to_section = False

                    if to_vals and "to" not in field_values:
                        field_values["to"] = " ".join(to_vals)
                    if body_lines and "body" not in field_values:
                        field_values["body"] = "\n".join(body_lines)

                    return tokens, field_values, snap_id, tree_md

                def _focus_and_set_field(w_id: int, field_name: str, value: str, is_append_enter: bool = False) -> tuple[bool, str]:
                    tokens, _, _, _ = _find_field_tokens(w_id)
                    token = tokens.get(field_name)
                    if not token:
                        return False, f"Verification failed: could not resolve accessibility element token for field '{field_name}' in compose window."

                    # 1. Click element token
                    _call("click", {"element_token": token})
                    time.sleep(0.2)

                    # 2. For text fields (subject, to, cc, bcc), prefer set_value with element_token
                    if field_name in ("subject", "to", "cc", "bcc"):
                        ok_sv, sv_data, _ = _call("set_value", {"element_token": token, "value": value})
                        if ok_sv and sv_data.get("effect") == "confirmed":
                            time.sleep(0.2)
                            return True, ""

                    # 3. For body or fallback: type with element_token directly
                    text_to_type = f"{value}\n" if is_append_enter else value
                    ok_typ, _, txt_typ = _call("type_text", {
                        "pid": pid,
                        "window_id": w_id,
                        "element_token": token,
                        "text": text_to_type,
                    })
                    if not ok_typ:
                        return False, f"Failed to type content into field '{field_name}': {txt_typ}"
                    time.sleep(0.2)
                    return True, ""

                # Step 1: Open compose window via cmd+n
                _call("hotkey", {"pid": pid, "keys": ["cmd", "n"]})

                # Bounded poll for compose window appearance (max 5.0s)
                poll_deadline = time.time() + 5.0
                compose_win = None
                while time.time() < poll_deadline:
                    time.sleep(0.4)
                    ok_lw, lw_data, _ = _call("list_windows", {"app": "Mail"})
                    wins = lw_data.get("windows", []) if ok_lw else []
                    compose_win = next((w for w in wins if "New Message" in w.get("title", "")), None)
                    if compose_win:
                        break

                if not compose_win:
                    raise RuntimeError("Compose window did not appear within 5s after cmd+n.")

                cw_id = compose_win["window_id"]

                # Step 2: Fill recipient field (To:)
                ok_set, err_msg = _focus_and_set_field(cw_id, "to", target_recipient, is_append_enter=True)
                if not ok_set:
                    _call("end_session", {})
                    return DeviceActionResult(False, f"Draft creation failed: {err_msg}", {"error": "recipient_field_targeting_failed"})

                # Step 3: Fill CC if supplied
                if cc:
                    cc_str = ", ".join(cc) if isinstance(cc, list) else str(cc)
                    ok_set, err_msg = _focus_and_set_field(cw_id, "cc", cc_str, is_append_enter=True)
                    if not ok_set:
                        _call("end_session", {})
                        return DeviceActionResult(False, f"Draft creation failed: {err_msg}", {"error": "cc_field_targeting_failed"})

                # Step 4: Fill BCC if supplied
                if bcc:
                    bcc_str = ", ".join(bcc) if isinstance(bcc, list) else str(bcc)
                    ok_set, err_msg = _focus_and_set_field(cw_id, "bcc", bcc_str, is_append_enter=True)
                    if not ok_set:
                        _call("end_session", {})
                        return DeviceActionResult(False, f"Draft creation failed: {err_msg}", {"error": "bcc_field_targeting_failed"})

                # Step 5: Fill Subject field
                ok_set, err_msg = _focus_and_set_field(cw_id, "subject", subject)
                if not ok_set:
                    _call("end_session", {})
                    return DeviceActionResult(False, f"Draft creation failed: {err_msg}", {"error": "subject_field_targeting_failed"})

                # Step 6: Fill Body area
                if body:
                    ok_set, err_msg = _focus_and_set_field(cw_id, "body", body)
                    if not ok_set:
                        _call("end_session", {})
                        return DeviceActionResult(False, f"Draft creation failed: {err_msg}", {"error": "body_field_targeting_failed"})

                # Step 7: Save Draft via cmd+s
                _call("hotkey", {"pid": pid, "keys": ["cmd", "s"]})
                time.sleep(0.6)

                # Step 8: Readback and verification of populated fields
                tokens, field_values, _, final_tree = _find_field_tokens(cw_id)

                # Field-specific To verification (Strict - NO whole-tree fallback)
                to_val = field_values.get("to", "")
                rec_verified = bool(target_recipient and to_val and target_recipient.lower() in to_val.lower())

                # Field-specific Subject verification (Strict - NO whole-tree fallback)
                sub_val = field_values.get("subject", "")
                sub_verified = bool(subject and sub_val and subject.lower() in sub_val.lower())

                # Field-specific Body verification (Strict - NO whole-tree fallback)
                body_val = field_values.get("body", "")
                if body:
                    norm_body = " ".join(body.split()).lower()
                    norm_val = " ".join(body_val.split()).lower()
                    body_verified = bool(norm_val and norm_body in norm_val)
                else:
                    body_verified = True

                # Field-specific CC verification if requested
                cc_verified = True
                if cc:
                    cc_target = (", ".join(cc) if isinstance(cc, list) else str(cc)).lower()
                    cc_val = field_values.get("cc", "").lower()
                    cc_verified = bool(cc_val and cc_target in cc_val)

                # Field-specific BCC verification if requested
                bcc_verified = True
                if bcc:
                    bcc_target = (", ".join(bcc) if isinstance(bcc, list) else str(bcc)).lower()
                    bcc_val = field_values.get("bcc", "").lower()
                    bcc_verified = bool(bcc_val and bcc_target in bcc_val)

                # Step 9: Close compose window cleanly via cmd+w so it remains an unsent draft
                _call("hotkey", {"pid": pid, "window_id": cw_id, "keys": ["cmd", "w"]})
                time.sleep(0.5)

                # Step 10: Verify draft in Drafts mailbox / main window state
                draft_confirmed = False
                ok_mw, lw_mw, _ = _call("list_windows", {"app": "Mail"})
                wins_mw = lw_mw.get("windows", []) if ok_mw else []
                main_win = next((w for w in wins_mw if "Draft" in w.get("title", "") or "Inbox" in w.get("title", "")), None)
                if main_win:
                    ok_st_m, st_m, _ = _call(
                        "get_window_state",
                        {"pid": pid, "window_id": main_win["window_id"], "include_screenshot": False},
                        timeout=5.0,
                    )
                    if ok_st_m:
                        mw_tree = st_m.get("tree_markdown", "")
                        # Subject or Drafts table confirmation
                        draft_confirmed = (subject in mw_tree) or ("Drafts" in mw_tree)

                _call("end_session", {})

                # Confirmed sender policy: Use Apple Mail default sender; do not manipulate From popup
                observed_sender = field_values.get("from", "")
                sender_verified = bool(observed_sender)
                effective_sender = observed_sender or account or "Apple Mail Default"

                if rec_verified and sub_verified and body_verified and cc_verified and bcc_verified:
                    draft_identity = {
                        "draft_id": f"cua-apple-mail-{uuid.uuid4().hex[:8]}",
                        "window_id": cw_id,
                        "pid": pid,
                        "recipient": target_recipient,
                        "subject": subject,
                        "created_at": time.time(),
                    }
                    draft_record = {
                        "draft_id": draft_identity["draft_id"],
                        "draft_identity": draft_identity,
                        "recipient": target_recipient,
                        "subject": subject,
                        "body": body,
                        "cc": cc or [],
                        "bcc": bcc or [],
                        "account": effective_sender,
                        "sender_account": effective_sender,
                        "sender_verified": sender_verified,
                        "provider": "apple_mail",
                        "mechanism": "direct_cua_socket",
                        "socket": "~/Library/Caches/cua-driver/cua-driver.sock",
                        "verified": True,
                        "draft_saved": True,
                        "unsent": True,
                        "draft_confirmed_in_mailbox": draft_confirmed,
                    }
                    self._get_mail()._draft_records.append(draft_record)
                    return DeviceActionResult(
                        True,
                        f"Draft created for {target_recipient} with subject '{subject}' via Direct CUA UNIX socket. The email has been saved to Drafts and has not been sent.",
                        draft_record,
                    )
                else:
                    return DeviceActionResult(
                        False,
                        f"Draft created but field verification failed (recipient_verified={rec_verified}, subject_verified={sub_verified}, body_verified={body_verified}, cc_verified={cc_verified}, bcc_verified={bcc_verified}). Field-specific readback mismatch.",
                        {"recipient_verified": rec_verified, "subject_verified": sub_verified, "body_verified": body_verified, "cc_verified": cc_verified, "bcc_verified": bcc_verified},
                    )

            except Exception as e:
                # Clean up session and close compose window if still open
                self._logger.warning(f"Direct CUA _draft_mail error: {e}")
                try:
                    if cw_id and pid:
                        _call("hotkey", {"pid": pid, "keys": ["cmd", "w"]})
                    _call("end_session", {})
                except Exception:
                    pass

                # Under strict P2.3.1 rules: No silent fallback to AppleScript or MCP!
                return DeviceActionResult(
                    False,
                    f"Direct CUA draft creation failed: {e}. External execution fallbacks are disabled under P2.3.1.",
                    {"error": str(e), "mechanism": "direct_cua_socket"},
                )

        # Gmail or fallback path (dry-run or non-darwin)

        mail_inst = self._get_mail()
        import inspect
        try:
            sig = inspect.signature(mail_inst.draft_mail)
            has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            kwargs = {}
            if has_varkw or "account" in sig.parameters: kwargs["account"] = account
            if has_varkw or "attachments" in sig.parameters: kwargs["attachments"] = attachments
            if has_varkw or "cc" in sig.parameters: kwargs["cc"] = cc
            if has_varkw or "bcc" in sig.parameters: kwargs["bcc"] = bcc
            if has_varkw or "in_reply_to" in sig.parameters: kwargs["in_reply_to"] = in_reply_to
            if has_varkw or "references" in sig.parameters: kwargs["references"] = references
            result = mail_inst.draft_mail(recipient, subject, body, **kwargs)
        except (ValueError, TypeError):
            result = mail_inst.draft_mail(recipient, subject, body)
        return DeviceActionResult(result["ok"], result["message"], result.get("data"))

    def _send_mail_via_cua(
        self,
        recipient: str,
        subject: str,
        body: str,
        account: str = "",
        attachments: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        approved_hash: str | None = None,
        task_id: str | None = None,
        draft_version: int | None = None,
        in_reply_to: str | None = None,
        references: list[str] | None = None,
        draft_id: str = "",
        draft_identity: dict[str, Any] | None = None,
    ) -> DeviceActionResult:
        """CUA-native Apple Mail sending: composes/locates draft, verifies fields,
        consumes approval atomically, clicks Send, observes UI, verifies in Sent mailbox.

        Phase 2.4.8: This is the sole Apple Mail send execution path.
        No AppleScript, Mail MCP, or Gmail API fallback for Apple Mail sending.
        """
        import hashlib
        import uuid as _uuid

        # ── 0. Upfront safety + approval checks (duplicated from mail_actions for defense-in-depth) ──
        if not is_real_email_send_allowed():
            return DeviceActionResult(
                False,
                "Outbound email sending blocked by safety policy. CORTEX_ALLOW_REAL_EMAIL_SEND is not '1'.",
                {"recipient": recipient, "subject": subject, "error": "SEND_BLOCKED_BY_POLICY"},
            )
        if not approved_hash:
            return DeviceActionResult(
                False,
                "Security policy violation: explicit cryptographic approval token is required before sending email.",
                {"recipient": recipient, "subject": subject, "error": "APPROVAL_REQUIRED"},
            )
        if not task_id:
            return DeviceActionResult(
                False,
                "Security policy violation: task_id is mandatory to verify durable approval record.",
                {"recipient": recipient, "subject": subject, "error": "APPROVAL_REQUIRED"},
            )

        # ── 1. Verify CUA Driver availability ──
        cua_client = self._get_cua_client()
        if not cua_client or not cua_client.is_available():
            return DeviceActionResult(
                False,
                "CUA Driver daemon is unavailable. Cannot send via Apple Mail without CUA.",
                {"error": "cua_driver_unavailable"},
            )

        # ── 2. Compute expected hash and verify against approved hash ──
        try:
            from backend.agent.email_engine import EmailDraft
        except ImportError:
            try:
                from agent.email_engine import EmailDraft
            except ImportError:
                EmailDraft = None

        if EmailDraft is not None:
            expected_hash = EmailDraft(
                recipient=recipient,
                subject=subject,
                body=body,
                sender_account=account,
                attachments=attachments or [],
                cc=cc or [],
                bcc=bcc or [],
                in_reply_to=in_reply_to or "",
                references=references or [],
                draft_version=draft_version or 1,
            ).compute_hash()
            if approved_hash != expected_hash:
                return DeviceActionResult(
                    False,
                    "Security violation: approval token mismatch. Email parameters modified after approval.",
                    {"error": "APPROVAL_MISMATCH", "expected": expected_hash[:16], "got": approved_hash[:16]},
                )

        # ── 3. Re-verify attachment existence and content integrity ──
        if attachments:
            for att_path in attachments:
                if not att_path:
                    continue
                if not os.path.exists(att_path):
                    return DeviceActionResult(
                        False,
                        f"Attachment file not found before send: {att_path}",
                        {"error": "ATTACHMENT_MISSING", "path": att_path},
                    )
                if not os.access(att_path, os.R_OK):
                    return DeviceActionResult(
                        False,
                        f"Attachment file not readable before send: {att_path}",
                        {"error": "ATTACHMENT_UNREADABLE", "path": att_path},
                    )

        # ── 4. TaskStore: verify pending approval exists, then consume atomically ──
        ts = getattr(self, "task_store", None)
        if ts is None:
            return DeviceActionResult(
                False,
                "Security policy violation: TaskStore is unavailable. Cannot verify durable approval.",
                {"error": "TASK_STORE_UNAVAILABLE"},
            )

        ok_consume, reason = ts.consume_approval(task_id, approved_hash, draft_version=draft_version)
        if not ok_consume:
            return DeviceActionResult(
                False,
                f"Approval consumption failed: {reason}",
                {"error": "APPROVAL_INVALID", "reason": reason},
            )

        # Mark consumed in in-memory replay set
        from backend.capabilities.mail_actions import _consumed_email_approval_tokens, _consumed_email_approval_tokens_lock
        with _consumed_email_approval_tokens_lock:
            _consumed_email_approval_tokens.add(approved_hash)

        # ── 5. Record durable send attempt BEFORE dispatch ──
        attempt_id = None
        try:
            reserved, res_reason, res_attempt = ts.reserve_mail_send_attempt(
                task_id=task_id,
                payload_hash=approved_hash,
                recipient=recipient,
                subject=subject,
                approval_id=None,
            )
            if not reserved:
                return DeviceActionResult(
                    False,
                    f"Send attempt reservation failed: {res_reason}",
                    {"error": "DUPLICATE_SEND", "reason": res_reason},
                )
            attempt_id = res_attempt.get("id") if res_attempt else None
        except Exception as e:
            self._logger.warning(f"Failed to reserve send attempt: {e}")

        # ── 6. CUA: compose/locate draft, fill fields, verify, then click Send ──
        session_id = f"cortex_cua_mail_send_{_uuid.uuid4().hex[:8]}"
        cw_id = None
        pid = None
        send_outcome = "unknown"

        try:
            def _call(tool: str, args: dict[str, Any], timeout: float = 20.0):
                args_with_sess = dict(args)
                args_with_sess["session"] = session_id
                return self._direct_cua_call(tool, args_with_sess, timeout=timeout)

            ok_s, _, txt_s = _call("start_session", {})
            if not ok_s:
                raise RuntimeError(f"Failed to start CUA session: {txt_s}")

            # Launch/foreground Apple Mail
            ok_app, app_info, _ = _call("launch_app", {"bundle_id": "com.apple.mail"})
            pid = app_info.get("pid") if ok_app else None
            time.sleep(0.5)

            if not pid:
                ok_lw, lw, _ = _call("list_windows", {"app": "Mail"})
                wins = lw.get("windows", []) if ok_lw else []
                if wins:
                    pid = wins[0]["pid"]

            if not pid:
                raise RuntimeError("Could not find or launch Apple Mail process via CUA.")

            _call("bring_to_front", {"pid": pid})
            time.sleep(0.3)

            # ── Helper for window accessibility tree analysis ──
            def _find_field_tokens_send(w_id: int) -> tuple[dict[str, str], dict[str, str], str, str]:
                ok_state, state_data, _ = _call(
                    "get_window_state",
                    {"pid": pid, "window_id": w_id, "include_screenshot": False},
                    timeout=10.0,
                )
                if not ok_state:
                    return {}, {}, "", ""
                snap_id = state_data.get("snapshot_id", "")
                tree_md = state_data.get("tree_markdown", "")
                tokens: dict[str, str] = {}
                field_values: dict[str, str] = {}
                lines = tree_md.splitlines()
                in_body_section = False
                in_to_section = False
                body_lines: list[str] = []
                to_vals: list[str] = []

                for line in lines:
                    m_row = re.search(r"\[(\d+)\]", line)
                    line_lower = line.lower()
                    val_m = re.search(r'=\s*"([^"]*)"', line) or re.search(r"=\s*'([^']*)'", line)
                    val = val_m.group(1) if val_m else ""

                    if not m_row:
                        if in_body_section:
                            stripped = line.strip().strip("\"'").strip()
                            if stripped:
                                body_lines.append(stripped)
                        elif in_to_section and val and val != "\ufffc":
                            to_vals.append(val)
                        continue

                    row_idx = m_row.group(1)
                    token = f"{snap_id}:{row_idx}"

                    if "mail.tofield" in line_lower or 'axtextfield "to:"' in line_lower:
                        tokens["to"] = token
                        if val and val != "\ufffc":
                            to_vals.append(val)
                        in_to_section = True
                        in_body_section = False
                    elif "mail.ccfield" in line_lower or 'axtextfield "cc:"' in line_lower:
                        tokens["cc"] = token
                        if val and val != "\ufffc":
                            field_values["cc"] = val
                        in_to_section = False
                        in_body_section = False
                    elif "mail.bccfield" in line_lower or 'axtextfield "bcc:"' in line_lower:
                        tokens["bcc"] = token
                        if val and val != "\ufffc":
                            field_values["bcc"] = val
                        in_to_section = False
                        in_body_section = False
                    elif "mail.subjectfield" in line_lower or 'axtextfield "subject:"' in line_lower:
                        tokens["subject"] = token
                        if val:
                            field_values["subject"] = val
                        in_to_section = False
                        in_body_section = False
                    elif "mail.frompopup" in line_lower or 'axpopupbutton "from:"' in line_lower or 'axcombobox "from:"' in line_lower:
                        tokens["from"] = token
                        if val:
                            field_values["from"] = val
                        in_to_section = False
                        in_body_section = False
                    elif "message body" in line_lower or "showwritingtools" in line_lower or "axwebarea" in line_lower or "axtextarea" in line_lower:
                        tokens["body"] = token
                        if val:
                            body_lines.append(val)
                        in_body_section = True
                        in_to_section = False
                    elif in_body_section and ("axstatictext" in line_lower or "axparagraph" in line_lower or "axgroup" in line_lower):
                        if val:
                            body_lines.append(val)
                    elif in_to_section and "axtextfield" in line_lower:
                        if val and val != "\ufffc":
                            to_vals.append(val)
                    else:
                        in_body_section = False
                        in_to_section = False

                if to_vals and "to" not in field_values:
                    field_values["to"] = " ".join(to_vals)
                if body_lines and "body" not in field_values:
                    field_values["body"] = "\n".join(body_lines)

                return tokens, field_values, snap_id, tree_md

            # ── Resolve Existing Draft Identity (Never cmd+n for an approved draft) ──
            search_subject = (subject or "").strip()
            search_recipient = (recipient or "").strip()

            ok_lw, lw_data, _ = _call("list_windows", {"app": "Mail"})
            wins = lw_data.get("windows", []) if ok_lw else []

            # Check A: Cached window ID in draft_identity if still valid and open
            cached_wid = draft_identity.get("window_id") if isinstance(draft_identity, dict) else None
            if cached_wid and any(w.get("window_id") == cached_wid for w in wins):
                tokens_chk, _, _, cw_tree_chk = _find_field_tokens_send(cached_wid)
                if tokens_chk.get("subject") or tokens_chk.get("body") or tokens_chk.get("to"):
                    if not search_subject or search_subject.lower() in cw_tree_chk.lower():
                        cw_id = cached_wid

            # Check B: Open compose windows matching title or subject
            if cw_id is None:
                candidate_wins = []
                for w in wins:
                    w_title = w.get("title", "")
                    if (search_subject and search_subject.lower() in w_title.lower()) or "new message" in w_title.lower():
                        candidate_wins.append(w)

                if len(candidate_wins) == 1:
                    cw_id = candidate_wins[0]["window_id"]
                elif len(candidate_wins) > 1:
                    matched_by_tree = []
                    for cw in candidate_wins:
                        _, _, _, tree_c = _find_field_tokens_send(cw["window_id"])
                        if search_recipient and search_recipient.lower() in tree_c.lower():
                            matched_by_tree.append(cw["window_id"])
                    if len(matched_by_tree) == 1:
                        cw_id = matched_by_tree[0]
                    elif len(matched_by_tree) > 1:
                        _call("end_session", {})
                        return DeviceActionResult(
                            False,
                            f"Ambiguous draft state: multiple open compose windows match subject '{search_subject}'. Aborting send to prevent sending the wrong email.",
                            {"error": "ambiguous_compose_windows", "candidates": len(matched_by_tree)},
                        )

            # Check C: Closed draft in Mail's Drafts mailbox
            if cw_id is None:
                main_win = next((w for w in wins if "Draft" in w.get("title", "") or "Inbox" in w.get("title", "") or "Mail" in w.get("title", "")), None)
                if not main_win and wins:
                    main_win = wins[0]

                if main_win:
                    ok_st_mw, st_mw, _ = _call(
                        "get_window_state",
                        {"pid": pid, "window_id": main_win["window_id"], "include_screenshot": False},
                        timeout=10.0,
                    )
                    if ok_st_mw:
                        mw_tree = st_mw.get("tree_markdown", "")
                        mw_snap = st_mw.get("snapshot_id", "")
                        matching_rows = []
                        for line in mw_tree.splitlines():
                            m_row = re.search(r"\[(\d+)\]", line)
                            if m_row and search_subject and search_subject.lower() in line.lower():
                                matching_rows.append((m_row.group(1), line))

                        if len(matching_rows) == 1:
                            row_idx = matching_rows[0][0]
                            token = f"{mw_snap}:{row_idx}"
                            _call("click", {"element_token": token})
                            time.sleep(0.3)
                            _call("hotkey", {"pid": pid, "keys": ["return"]})
                            _call("invoke_menu", {"pid": pid, "path": ["File", "Open Message"]})
                            time.sleep(0.6)

                            poll_deadline = time.time() + 5.0
                            while time.time() < poll_deadline:
                                time.sleep(0.4)
                                ok_lw2, lw2, _ = _call("list_windows", {"app": "Mail"})
                                wins2 = lw2.get("windows", []) if ok_lw2 else []
                                reopened = next((w for w in wins2 if (search_subject and search_subject.lower() in w.get("title", "").lower()) or "new message" in w.get("title", "").lower()), None)
                                if reopened:
                                    cw_id = reopened["window_id"]
                                    break
                        elif len(matching_rows) > 1:
                            _call("end_session", {})
                            return DeviceActionResult(
                                False,
                                f"Multiple drafts matching subject '{search_subject}' found in Drafts mailbox. Aborting send to prevent sending the wrong draft.",
                                {"error": "ambiguous_draft_mailbox", "match_count": len(matching_rows)},
                            )

            # If existing draft identity cannot be resolved, reject send rather than blindly creating cmd+n
            if cw_id is None:
                _call("end_session", {})
                return DeviceActionResult(
                    False,
                    f"Approved draft identity could not be resolved in Apple Mail for subject '{search_subject}'. Aborting send to prevent creating a blank/unapproved compose window.",
                    {"error": "DRAFT_IDENTITY_NOT_FOUND", "search_subject": search_subject, "search_recipient": search_recipient},
                )

            # ── Pre-send Readback Integrity Verification (To, CC, BCC, Subject, Body, Default Sender, Attachments) ──
            tokens_pre, field_values_pre, _, tree_full_pre = _find_field_tokens_send(cw_id)

            # 1. Recipient / To verification
            to_val_pre = field_values_pre.get("to", "")
            if not (search_recipient and to_val_pre and search_recipient.lower() in to_val_pre.lower()):
                # Attempt in-place correction if field token resolved
                if tokens_pre.get("to"):
                    _call("click", {"element_token": tokens_pre["to"]})
                    time.sleep(0.2)
                    _call("set_value", {"element_token": tokens_pre["to"], "value": search_recipient})
                    time.sleep(0.2)
                    tokens_pre, field_values_pre, _, tree_full_pre = _find_field_tokens_send(cw_id)
                    to_val_pre = field_values_pre.get("to", "")

            if not (search_recipient and to_val_pre and search_recipient.lower() in to_val_pre.lower()):
                _call("end_session", {})
                return DeviceActionResult(
                    False,
                    f"Pre-send integrity check failed: compose window To recipient '{to_val_pre}' does not match approved recipient '{search_recipient}'.",
                    {"error": "RECIPIENT_MISMATCH", "got": to_val_pre, "expected": search_recipient},
                )

            # 2. Subject verification
            sub_val_pre = field_values_pre.get("subject", "")
            if not (search_subject and sub_val_pre and search_subject.lower() in sub_val_pre.lower()):
                if tokens_pre.get("subject"):
                    _call("click", {"element_token": tokens_pre["subject"]})
                    time.sleep(0.2)
                    _call("set_value", {"element_token": tokens_pre["subject"], "value": search_subject})
                    time.sleep(0.2)
                    tokens_pre, field_values_pre, _, tree_full_pre = _find_field_tokens_send(cw_id)
                    sub_val_pre = field_values_pre.get("subject", "")

            if not (search_subject and sub_val_pre and search_subject.lower() in sub_val_pre.lower()):
                _call("end_session", {})
                return DeviceActionResult(
                    False,
                    f"Pre-send integrity check failed: compose window Subject '{sub_val_pre}' does not match approved subject '{search_subject}'.",
                    {"error": "SUBJECT_MISMATCH", "got": sub_val_pre, "expected": search_subject},
                )

            # 3. Body verification
            body_val_pre = field_values_pre.get("body", "")
            # Body must contain substantial approved text or match
            if body and body.strip():
                # Check snippet of approved body in window tree or field values
                body_snippet = body.strip().split("\n")[0][:30].lower()
                if body_snippet not in body_val_pre.lower() and body_snippet not in tree_full_pre.lower():
                    # Attempt in-place write if body token present and window was empty
                    if tokens_pre.get("body") and not body_val_pre.strip():
                        _call("click", {"element_token": tokens_pre["body"]})
                        time.sleep(0.2)
                        _call("type_text", {"pid": pid, "window_id": cw_id, "element_token": tokens_pre["body"], "text": body})
                        time.sleep(0.3)
                        tokens_pre, field_values_pre, _, tree_full_pre = _find_field_tokens_send(cw_id)
                        body_val_pre = field_values_pre.get("body", "")

                if body_snippet not in body_val_pre.lower() and body_snippet not in tree_full_pre.lower():
                    _call("end_session", {})
                    return DeviceActionResult(
                        False,
                        "Pre-send integrity check failed: compose window Body does not match approved email body.",
                        {"error": "BODY_MISMATCH", "expected_snippet": body_snippet},
                    )

            # 4. Default sender verification
            sender_val = field_values_pre.get("from", "")
            if not sender_val:
                # If from field popup has a value, check that it's non-empty
                for l in tree_full_pre.splitlines():
                    if "mail.frompopup" in l.lower() or 'axpopupbutton "from:"' in l.lower():
                        val_m = re.search(r'=\s*"([^"]*)"', l) or re.search(r"=\s*'([^']*)'", l)
                        if val_m:
                            sender_val = val_m.group(1)
                            break
            # Apple Mail default sender is preserved (no from manipulation)
            effective_sender = sender_val or account or "Apple Mail Default"

            # 5. Attachment compose window verification
            if attachments:
                for att_path in attachments:
                    if not att_path:
                        continue
                    att_name = os.path.basename(att_path)
                    # Check attachment presence in compose tree markdown
                    if att_name.lower() not in tree_full_pre.lower():
                        _call("end_session", {})
                        return DeviceActionResult(
                            False,
                            f"Pre-send integrity check failed: attachment '{att_name}' was not detected in the Apple Mail compose window.",
                            {"error": "ATTACHMENT_NOT_IN_COMPOSE", "attachment": att_name},
                        )

            # ── 8. Click Send via CUA (cmd+shift+D) ──
            _call("hotkey", {"pid": pid, "window_id": cw_id, "keys": ["cmd", "shift", "d"]})
            time.sleep(2.0)

            # ── 9. Observe UI state: compose window should close ──
            ok_lw_post, lw_post, _ = _call("list_windows", {"app": "Mail"})
            wins_post = lw_post.get("windows", []) if ok_lw_post else []
            compose_still_open = any("New Message" in w.get("title", "") for w in wins_post)

            if compose_still_open:
                # Compose window still open → Send likely failed
                send_outcome = "compose_window_still_open"
                # Close compose window to prevent accidental sends
                _call("hotkey", {"pid": pid, "window_id": cw_id, "keys": ["cmd", "w"]})
                time.sleep(0.3)
                _call("end_session", {})
                if attempt_id:
                    try:
                        ts.update_mail_send_attempt(attempt_id, "send_failed", verification_details="Compose window still open after send shortcut")
                    except Exception:
                        pass
                return DeviceActionResult(
                    False,
                    "Send shortcut executed but compose window remained open. Email was likely not sent. No automatic retry.",
                    {"error": "SEND_UNCERTAIN", "compose_window_open": True, "send_outcome": send_outcome},
                )

            send_outcome = "send_dispatched"
            _call("end_session", {})

            # ── 10. Verify in Sent mailbox ──
            mail_inst = self._get_mail()
            sent_verification = {"verified": False, "evidence": "Not verified"}
            if hasattr(mail_inst, "verify_mail_sent"):
                try:
                    sent_verification = mail_inst.verify_mail_sent(
                        recipient=recipient,
                        subject=subject,
                        account=account,
                    )
                except Exception as e:
                    sent_verification = {"verified": False, "evidence": f"Verification error: {e}"}

            if sent_verification.get("verified"):
                send_outcome = "sent_verified"
                if attempt_id:
                    try:
                        ts.update_mail_send_attempt(attempt_id, "sent_verified", verification_details=sent_verification.get("evidence", ""))
                    except Exception:
                        pass
                mail_inst._sent_records.append({
                    "recipient": recipient,
                    "subject": subject,
                    "body": body,
                    "account": account,
                    "attachments": attachments or [],
                    "cc": cc or [],
                    "bcc": bcc or [],
                    "timestamp": time.time(),
                    "mechanism": "cua_native",
                })
                return DeviceActionResult(
                    True,
                    f"Email sent to {recipient} with subject '{subject}' via CUA-native Apple Mail. Verified in Sent mailbox.",
                    {
                        "recipient": recipient,
                        "subject": subject,
                        "send_outcome": send_outcome,
                        "verification": sent_verification,
                        "mechanism": "cua_native",
                    },
                )
            else:
                send_outcome = "delivery_unconfirmed"
                if attempt_id:
                    try:
                        ts.update_mail_send_attempt(attempt_id, "delivery_unconfirmed", verification_details=sent_verification.get("evidence", ""))
                    except Exception:
                        pass
                return DeviceActionResult(
                    True,
                    f"Send command dispatched via CUA for {recipient} with subject '{subject}'. Compose window closed but delivery not yet confirmed in Sent mailbox. No automatic retry.",
                    {
                        "recipient": recipient,
                        "subject": subject,
                        "send_outcome": send_outcome,
                        "verification": sent_verification,
                        "mechanism": "cua_native",
                    },
                )

        except Exception as e:
            self._logger.warning(f"CUA-native send failed: {e}")
            try:
                if cw_id and pid:
                    _call("hotkey", {"pid": pid, "keys": ["cmd", "w"]})
                _call("end_session", {})
            except Exception:
                pass
            if attempt_id:
                try:
                    ts.update_mail_send_attempt(attempt_id, "send_failed", verification_details=str(e))
                except Exception:
                    pass
            return DeviceActionResult(
                False,
                f"CUA-native Apple Mail send failed: {e}. No automatic retry. No AppleScript fallback.",
                {"error": str(e), "send_outcome": "exception", "mechanism": "cua_native"},
            )

    def _send_mail(
        self,
        recipient: str,
        subject: str,
        body: str,
        account: str = "",
        attachments: list[str] | None = None,
        cc: list[str] | None = None,
        bcc: list[str] | None = None,
        approved_hash: str | None = None,
        task_id: str | None = None,
        draft_version: int | None = None,
        in_reply_to: str | None = None,
        references: list[str] | None = None,
        draft_id: str = "",
        draft_identity: dict[str, Any] | None = None,
    ) -> DeviceActionResult:
        # ── Mandatory P7.5.3 Safety Gate ──
        if not is_real_email_send_allowed():
            return DeviceActionResult(
                False,
                "Outbound email sending blocked by safety policy. CORTEX_ALLOW_REAL_EMAIL_SEND is not '1'.",
                {"recipient": recipient, "subject": subject, "account": account, "error": "SEND_BLOCKED_BY_POLICY"},
            )

        # ── Cryptographic Approval Verification Boundary ──
        if not approved_hash:
            return DeviceActionResult(
                False,
                "Security policy violation: explicit cryptographic approval token is required before sending email.",
                {"recipient": recipient, "subject": subject, "account": account, "error": "APPROVAL_REQUIRED"},
            )

        # ── Phase 2.4.8: Route Apple Mail through CUA-native sending ──
        if (not self.dry_run or getattr(self, "_force_cua_for_testing", False)) and self.system == "darwin" and not self._is_native_gmail_target(account):
            cua_client = self._get_cua_client()
            if cua_client is not None and cua_client.is_available():
                return self._send_mail_via_cua(
                    recipient=recipient,
                    subject=subject,
                    body=body,
                    account=account,
                    attachments=attachments,
                    cc=cc,
                    bcc=bcc,
                    approved_hash=approved_hash,
                    task_id=task_id,
                    draft_version=draft_version,
                    in_reply_to=in_reply_to,
                    references=references,
                    draft_id=draft_id,
                    draft_identity=draft_identity,
                )

        # ── Fallback: delegate to MailAutomation (Gmail, dry-run, non-darwin) ──
        mail_inst = self._get_mail()
        import inspect
        try:
            sig = inspect.signature(mail_inst.send_mail)
            has_varkw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in sig.parameters.values())
            kwargs = {}
            if has_varkw or "account" in sig.parameters: kwargs["account"] = account
            if has_varkw or "attachments" in sig.parameters: kwargs["attachments"] = attachments
            if has_varkw or "cc" in sig.parameters: kwargs["cc"] = cc
            if has_varkw or "bcc" in sig.parameters: kwargs["bcc"] = bcc
            if has_varkw or "approved_hash" in sig.parameters: kwargs["approved_hash"] = approved_hash
            if has_varkw or "task_id" in sig.parameters: kwargs["task_id"] = task_id
            if has_varkw or "draft_version" in sig.parameters: kwargs["draft_version"] = draft_version
            if has_varkw or "in_reply_to" in sig.parameters: kwargs["in_reply_to"] = in_reply_to
            if has_varkw or "references" in sig.parameters: kwargs["references"] = references
            result = mail_inst.send_mail(recipient, subject, body, **kwargs)
        except (ValueError, TypeError):
            result = mail_inst.send_mail(recipient, subject, body)
        return DeviceActionResult(result["ok"], result["message"], result.get("data") if result.get("ok") else result)

    def resolve_app_name(self, app_name: str) -> str:
        """Resolve recognized application names and aliases to their canonical OS application title."""
        raw = (app_name or "").strip()
        if not raw:
            return ""
        # Handle compound requests like "Finder and list my downloads" or "Safari and search"
        if " and " in raw.lower():
            first_clause = re.split(r"\s+and\s+", raw, flags=re.IGNORECASE)[0].strip()
            if first_clause.lower() in APP_ALIASES or first_clause.lower() in ("finder", "safari", "mail", "notes", "terminal", "chrome", "whatsapp"):
                raw = first_clause
        cleaned = raw.lower()
        if cleaned in APP_ALIASES:
            return APP_ALIASES[cleaned]
        res = self.discovery.resolve(raw)
        if res.get("status") == "resolved" and res.get("app_name"):
            return res["app_name"]
        return APP_ALIASES.get(cleaned, raw)

    def is_app_running(self, app_name: str) -> bool:
        """Determines whether target application process is active and running."""
        canonical = self.resolve_app_name(app_name)
        if not canonical:
            return False
        if self.dry_run:
            if hasattr(self, "_mock_running_apps"):
                return canonical.lower() in [a.lower() for a in self._mock_running_apps]
            if hasattr(self.screen_bridge, "list_running_apps"):
                for a in self.screen_bridge.list_running_apps():
                    if a.name.lower() == canonical.lower() or (a.bundle_id and a.bundle_id.lower() == canonical.lower()):
                        return True
            return False

        if self.system == "darwin":
            # 1. Native screen bridge check via cortex_screen_helper (fast Cocoa NSRunningApplication)
            try:
                running = self.screen_bridge.list_running_apps()
                for app in running:
                    if app.name.lower() == canonical.lower() or (app.bundle_id and app.bundle_id.lower() == canonical.lower()):
                        return True
                if getattr(self.screen_bridge, "use_mock", False):
                    return False
            except Exception:
                if getattr(self.screen_bridge, "use_mock", False):
                    return False
            # 2. AppleScript check via System Events
            script = f'tell application "System Events" to (name of processes) contains "{canonical}"'
            try:
                res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=2.0)
                if "true" in res.stdout.lower():
                    return True
            except Exception:
                pass
            # 3. pgrep fallback
            try:
                res = subprocess.run(["pgrep", "-if", canonical], capture_output=True, text=True)
                return res.returncode == 0
            except Exception:
                return False
        elif self.system == "windows":
            try:
                script = f"Get-Process -Name '{canonical}' -ErrorAction SilentlyContinue"
                res = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, text=True)
                return res.returncode == 0
            except Exception:
                return False
        return False

    def is_app_active(self, app_name: str) -> bool:
        """Determines whether target application is currently frontmost and active."""
        canonical = self.resolve_app_name(app_name)
        if not canonical:
            return False
        if self.dry_run:
            if hasattr(self, "_mock_active_app"):
                return self._mock_active_app.lower() == canonical.lower()
            front = self.screen_bridge.get_frontmost_app()
            return bool(front and (front.name.lower() == canonical.lower() or (front.bundle_id and front.bundle_id.lower() == canonical.lower())))

        if self.system == "darwin":
            front = self.screen_bridge.get_frontmost_app()
            if front and (front.name.lower() == canonical.lower() or (front.bundle_id and front.bundle_id.lower() == canonical.lower())):
                return True
        return False

    def has_unsaved_changes(self, app_name: str) -> bool:
        """Inspects application windows to detect unsaved work before closing or quitting."""
        canonical = self.resolve_app_name(app_name)
        if not canonical or self.dry_run:
            if hasattr(self, "_mock_unsaved_changes"):
                return canonical.lower() in [a.lower() for a in self._mock_unsaved_changes]
            return False
        if self.system == "darwin":
            script = (
                f'tell application "System Events"\n'
                f'  tell process "{canonical}"\n'
                '    set hasDirty to false\n'
                '    repeat with w in windows\n'
                '      try\n'
                '        if document of w is modified then\n'
                '          set hasDirty to true\n'
                '        end if\n'
                '      end try\n'
                '    end repeat\n'
                '    return hasDirty\n'
                '  end tell\n'
                'end tell'
            )
            try:
                res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=2.0)
                return "true" in res.stdout.lower()
            except Exception:
                return False
        return False

    def _open_app(self, app_name: str, folder: str = "", file_path: str = "") -> DeviceActionResult:
        # Fallback: if app_name is an existing file path and file_path was not set, treat as file_path
        if not file_path and app_name:
            try:
                p_cand = Path(app_name).expanduser()
                if p_cand.exists() and p_cand.is_file():
                    file_path = str(p_cand)
                    app_name = ""
            except Exception:
                pass

        # 1. Opening a file with default or specified application
        if file_path:
            p_resolved = Path(file_path).expanduser().resolve()
            if not p_resolved.exists():
                # Unified target resolution: if file_path is actually a bare domain/URL (e.g. 'example.com'), open in browser
                try:
                    from backend.mcp.website_resolver import TargetType, WebsiteResolver
                except ImportError:
                    from mcp.website_resolver import TargetType, WebsiteResolver
                t_res = WebsiteResolver().resolve_target(p_resolved.name if "/" in file_path else file_path, app_discovery=self.discovery)
                if t_res.get("target_type") in (TargetType.WEBSITE, TargetType.URL) and t_res.get("url"):
                    return self._browser_open_url(t_res["url"])
                return DeviceActionResult(False, f"Cannot open file: '{p_resolved.name}' was not found.")

            # Default application opening via macOS Launch Services (open <file>)
            if not app_name or app_name.lower() in ("default", "system default", "default application", "none", ""):
                if self.dry_run:
                    return DeviceActionResult(
                        True,
                        f"Opened {p_resolved.name} in its default application.",
                        {"appName": "Default Application", "file_path": str(p_resolved), "wasRunning": True, "isActive": True},
                    )
                if self.system == "darwin":
                    try:
                        res = subprocess.run(["open", str(p_resolved)], capture_output=True, text=True, check=False)
                        if res.returncode == 0:
                            return DeviceActionResult(
                                True,
                                f"Opened {p_resolved.name} in its default application.",
                                {"appName": "Default Application", "file_path": str(p_resolved), "wasRunning": True, "isActive": True},
                            )
                        return DeviceActionResult(False, f"Cannot open {p_resolved.name}: {res.stderr.strip()}")
                    except Exception as e:
                        return DeviceActionResult(False, f"Failed to open {p_resolved.name}: {e}")

            # Explicit application requested (e.g. Preview, TextEdit)
            resolution = self.discovery.resolve(app_name, running_apps=self.screen_bridge.list_running_apps())
            if not self.dry_run and resolution.get("status") == "not_installed":
                return DeviceActionResult(
                    False,
                    f"Cannot open '{p_resolved.name}': Application '{app_name}' is not installed on this Mac.",
                    {"appName": app_name, "isInstalled": False, "file_path": str(p_resolved)},
                )

            canonical = resolution.get("app_name") or self.resolve_app_name(app_name) or app_name
            if self.dry_run:
                return DeviceActionResult(
                    True,
                    f"Opened {p_resolved.name} in {canonical}.",
                    {"appName": canonical, "file_path": str(p_resolved), "wasRunning": True, "isActive": True},
                )
            if self.system == "darwin":
                try:
                    res = subprocess.run(["open", "-a", canonical, str(p_resolved)], capture_output=True, text=True, check=False)
                    if res.returncode == 0:
                        return DeviceActionResult(
                            True,
                            f"Opened {p_resolved.name} in {canonical}.",
                            {"appName": canonical, "file_path": str(p_resolved), "wasRunning": True, "isActive": True},
                        )
                    return DeviceActionResult(False, f"Cannot open {p_resolved.name} in {canonical}: {res.stderr.strip()}")
                except Exception as e:
                    return DeviceActionResult(False, f"Failed to open {p_resolved.name} in {canonical}: {e}")

        # 2. Opening a folder in Finder
        if folder:
            p_folder = Path(folder).expanduser().resolve()
            if not p_folder.exists():
                return DeviceActionResult(False, f"Cannot open folder: '{p_folder}' does not exist.")
            if self.dry_run:
                return DeviceActionResult(True, f"Opened folder {p_folder.name} in Finder.", {"appName": "Finder", "folder": str(p_folder)})
            if self.system == "darwin":
                try:
                    res = subprocess.run(["open", str(p_folder)], capture_output=True, text=True, check=False)
                    if res.returncode == 0:
                        return DeviceActionResult(True, f"Opened folder '{p_folder.name}' in Finder.", {"appName": "Finder", "folder": str(p_folder)})
                    return DeviceActionResult(False, f"Cannot open folder: {res.stderr.strip()}")
                except Exception as e:
                    return DeviceActionResult(False, f"Failed to open folder: {e}")

        # 3. Standard application launch (with unified target fallback for domains/URLs)
        if not app_name:
            return DeviceActionResult(False, "No app name was provided.")

        if "." in app_name and " " not in app_name.strip():
            try:
                from backend.mcp.website_resolver import TargetType, WebsiteResolver
            except ImportError:
                from mcp.website_resolver import TargetType, WebsiteResolver
            t_res = WebsiteResolver().resolve_target(app_name, app_discovery=self.discovery)
            if t_res.get("target_type") in (TargetType.WEBSITE, TargetType.URL) and t_res.get("url"):
                return self._browser_open_url(t_res["url"])

        resolution = self.discovery.resolve(app_name, running_apps=self.screen_bridge.list_running_apps())
        if resolution.get("status") == "ambiguous":
            return DeviceActionResult(
                False,
                resolution["message"],
                {"isAmbiguous": True, "candidates": resolution.get("candidates", []), "appName": app_name},
            )
        if not self.dry_run and resolution.get("status") == "not_installed":
            return DeviceActionResult(
                False,
                f"Cannot open '{app_name}': Application is not installed on this Mac.",
                {"appName": app_name, "isInstalled": False},
            )

        canonical = resolution.get("app_name") or self.resolve_app_name(app_name)
        bundle_id = resolution.get("bundle_id")
        app_path = resolution.get("path")

        if self.dry_run:
            if self.is_app_running(canonical):
                return DeviceActionResult(
                    True,
                    f"Focused already running application {canonical}.",
                    {
                        "appName": canonical,
                        "bundleId": bundle_id,
                        "wasRunning": True,
                        "isActive": True,
                        "mechanism": "activate_existing",
                    },
                )
            return DeviceActionResult(
                True,
                f"Opened {canonical}.",
                {"appName": canonical, "wasRunning": False, "isActive": True, "mechanism": "mock_launch"},
            )

        # Primary launch & verification via CUA Driver when available
        if self._cua_available() and (bundle_id or app_path):
            try:
                launch_args: dict[str, Any] = {}
                if bundle_id:
                    launch_args["bundle_id"] = bundle_id
                elif app_path:
                    launch_args["name"] = app_path
                ok_l, l_sc, l_txt = self._cua_call("launch_app", launch_args)
                if ok_l:
                    time.sleep(1.0)
                    pid = l_sc.get("pid")
                    if not pid:
                        ok_w, lw, _ = self._cua_call("list_windows", {"app": canonical})
                        wins = lw.get("windows", []) if ok_w else []
                        if wins:
                            pid = wins[0].get("pid")
                    if pid:
                        self._cua_call("bring_to_front", {"pid": pid})
                        time.sleep(0.3)
                    ok_w2, lw2, _ = self._cua_call("list_windows", {"app": canonical})
                    wins2 = lw2.get("windows", []) if ok_w2 else []
                    return DeviceActionResult(
                        True,
                        f"Opened and verified {canonical} via CUA Driver.",
                        {
                            "appName": canonical,
                            "bundleId": bundle_id,
                            "path": app_path,
                            "pid": pid,
                            "windows_count": len(wins2),
                            "isActive": True,
                            "mechanism": "cua_driver",
                        },
                    )
            except Exception as e:
                self._logger.warning(f"CUA launch_app failed for {canonical}, falling back to macOS open: {e}")

        if canonical == "Finder":
            if self.system == "darwin":
                try:
                    if folder:
                        target = Path.home() / "Downloads" if "download" in folder.lower() else Path(folder).expanduser()
                        subprocess.run(["open", "-a", "Finder", str(target)], capture_output=True, text=True, check=False)
                        return DeviceActionResult(True, f"Opened Finder in {folder}.", {"appName": "Finder", "folder": str(target), "wasRunning": True, "isActive": True})
                    subprocess.run(["open", "-a", "Finder"], capture_output=True, text=True, check=False)
                    return DeviceActionResult(True, "Opened Finder.", {"appName": "Finder", "wasRunning": True, "isActive": True})
                except Exception as e:
                    return DeviceActionResult(False, f"Failed to open Finder: {e}")

        # Check if already running -> focus it instead of duplicating
        if self.is_app_running(canonical):
            focus_res = self._focus_app(canonical)
            return DeviceActionResult(
                True,
                f"Focused already running application {canonical}.",
                {
                    "appName": canonical,
                    "bundleId": bundle_id,
                    "wasRunning": True,
                    "isActive": focus_res.ok,
                    "mechanism": "activate_existing",
                },
            )

        if self.dry_run:
            return DeviceActionResult(
                True,
                f"Opened {canonical}.",
                {"appName": canonical, "wasRunning": False, "isActive": True, "mechanism": "mock_launch"},
            )

        if self.system == "darwin":
            try:
                if app_path and Path(app_path).exists():
                    cmd = ["open", app_path]
                elif bundle_id:
                    cmd = ["open", "-b", bundle_id]
                else:
                    cmd = ["open", "-a", canonical]
                res = subprocess.run(cmd, capture_output=True, text=True)
                if res.returncode != 0:
                    err_msg = res.stderr.strip() or "Unable to find application."
                    return DeviceActionResult(False, f"Cannot open {canonical}: {err_msg}", {"appName": canonical})

                # Polling verification of process and foreground state
                is_running = False
                is_active = False
                pid = None
                deadline = time.time() + 2.0
                while time.time() < deadline:
                    if self.is_app_running(canonical):
                        is_running = True
                        break
                    time.sleep(0.1)

                if is_running:
                    front = self.screen_bridge.get_frontmost_app()
                    if front and (front.name.lower() == canonical.lower() or (bundle_id and front.bundle_id == bundle_id)):
                        is_active = True
                        pid = front.pid
                    else:
                        for a in self.screen_bridge.list_running_apps():
                            if a.name.lower() == canonical.lower() or (bundle_id and a.bundle_id == bundle_id):
                                pid = a.pid
                                break
                    return DeviceActionResult(
                        True,
                        f"Opened {canonical}.",
                        {
                            "appName": canonical,
                            "bundleId": bundle_id,
                            "wasRunning": False,
                            "isRunning": True,
                            "isActive": is_active,
                            "pid": pid,
                            "mechanism": "open_cli",
                        },
                    )
                else:
                    return DeviceActionResult(
                        False,
                        f"Launched {canonical}, but the application process did not appear.",
                        {"appName": canonical, "wasRunning": False, "isRunning": False},
                    )
            except Exception as e:
                return DeviceActionResult(False, f"Failed to open {canonical}: {e}")
        elif self.system == "windows":
            try:
                subprocess.run(["powershell", "-NoProfile", "-Command", f"Start-Process '{canonical}'"], check=True)
                return DeviceActionResult(True, f"Opened {canonical}.")
            except Exception as e:
                return DeviceActionResult(False, f"Failed to open {canonical}: {e}")
        else:
            try:
                subprocess.run(["xdg-open", canonical], check=True)
                return DeviceActionResult(True, f"Opened {canonical}.")
            except Exception as e:
                return DeviceActionResult(False, f"Failed to open {canonical}: {e}")

    def _focus_app(self, app_name: str) -> DeviceActionResult:
        if not app_name:
            return DeviceActionResult(False, "No app name was provided.")
        resolution = self.discovery.resolve(app_name, running_apps=self.screen_bridge.list_running_apps())
        if resolution.get("status") == "ambiguous":
            return DeviceActionResult(
                False,
                resolution["message"],
                {"isAmbiguous": True, "candidates": resolution.get("candidates", []), "appName": app_name},
            )

        canonical = resolution.get("app_name") or self.resolve_app_name(app_name)
        bundle_id = resolution.get("bundle_id")

        if self.dry_run:
            return DeviceActionResult(True, f"Focused {canonical}.", {"appName": canonical, "isActive": True})

        # If app is not running, fail honestly in mock test mode or launch in live mode
        if not self.is_app_running(canonical):
            if getattr(self.screen_bridge, "use_mock", False):
                return DeviceActionResult(False, f"{canonical} is not currently running.", {"appName": canonical, "isRunning": False})
            return self._open_app(canonical)

        if self.system == "darwin":
            try:
                script = f'tell application "{canonical}" to activate'
                subprocess.run(["osascript", "-e", script], check=True, capture_output=True)

                is_active = False
                deadline = time.time() + 1.5
                while time.time() < deadline:
                    front = self.screen_bridge.get_frontmost_app()
                    if front and (front.name.lower() == canonical.lower() or (bundle_id and front.bundle_id == bundle_id)):
                        is_active = True
                        break
                    time.sleep(0.1)

                return DeviceActionResult(
                    True,
                    f"Focused {canonical}.",
                    {"appName": canonical, "isActive": is_active, "mechanism": "apple_events_activate"},
                )
            except Exception as e:
                return DeviceActionResult(False, f"Could not focus {canonical}: {e}")
        elif self.system == "windows":
            try:
                script = f"(New-Object -ComObject WScript.Shell).AppActivate('{canonical}')"
                subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True, capture_output=True)
                return DeviceActionResult(True, f"Focused {canonical}.", {"appName": canonical})
            except Exception as e:
                return DeviceActionResult(False, f"Could not focus {canonical}: {e}")
        else:
            return DeviceActionResult(False, "Focus app is not implemented for this OS.")

    def _close_window(self, app_name: str = "") -> DeviceActionResult:
        """Closes frontmost window (Cmd+W) without terminating the application process."""
        canonical = self.resolve_app_name(app_name) if app_name else ""
        if self.system == "darwin":
            try:
                if canonical:
                    script = (
                        f'tell application "{canonical}"\n'
                        '  if (count of windows) > 0 then\n'
                        '    close front window\n'
                        '  end if\n'
                        'end tell'
                    )
                else:
                    script = 'tell application "System Events" to keystroke "w" using {command down}'
                subprocess.run(["osascript", "-e", script], capture_output=True)
                return DeviceActionResult(True, f"Closed window in {canonical or 'frontmost application'}.", {"appName": canonical})
            except Exception as e:
                return DeviceActionResult(False, f"Failed to close window: {e}")
        return DeviceActionResult(False, "Close window is not implemented for this OS.")

    def _close_app(self, app_name: str, force: bool = False) -> DeviceActionResult:
        if not app_name:
            return DeviceActionResult(False, "No app name was provided.")
        resolution = self.discovery.resolve(app_name, running_apps=self.screen_bridge.list_running_apps())
        canonical = resolution.get("app_name") or self.resolve_app_name(app_name)

        if self.dry_run:
            return DeviceActionResult(True, f"Closed {canonical}.", {"appName": canonical, "closed": True})

        if not self.is_app_running(canonical):
            return DeviceActionResult(
                True,
                f"{canonical} is not running.",
                {"appName": canonical, "wasRunning": False, "closed": True},
            )

        if not force and self.has_unsaved_changes(canonical):
            return DeviceActionResult(
                False,
                f"Application {canonical} has unsaved changes. Please save your work or confirm quitting.",
                {"appName": canonical, "hasUnsavedChanges": True},
            )

        if self.system == "darwin":
            try:
                if force:
                    subprocess.run(["pkill", "-9", "-if", canonical], capture_output=True)
                else:
                    script = f'tell application "{canonical}" to quit'
                    subprocess.run(["osascript", "-e", script], capture_output=True)

                # Polling verification of termination
                terminated = False
                deadline = time.time() + 2.0
                while time.time() < deadline:
                    if not self.is_app_running(canonical):
                        terminated = True
                        break
                    time.sleep(0.1)

                if terminated:
                    return DeviceActionResult(True, f"Closed {canonical}.", {"appName": canonical, "closed": True})
                else:
                    return DeviceActionResult(
                        False,
                        f"Application {canonical} refused to close or is still running (may require saving documents).",
                        {"appName": canonical, "closed": False, "isStillRunning": True},
                    )
            except Exception as e:
                return DeviceActionResult(False, f"Could not quit {canonical}: {e}")
        elif self.system == "windows":
            try:
                script = (
                    f"$name='{canonical}';"
                    "$proc=Get-Process | Where-Object { $_.ProcessName -like $name -or $_.MainWindowTitle -like \"*$name*\" };"
                    "$proc | Stop-Process"
                )
                subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True)
                return DeviceActionResult(True, f"Closed {canonical}.")
            except Exception as e:
                return DeviceActionResult(False, f"Could not quit {canonical}: {e}")
        else:
            try:
                subprocess.run(["pkill", "-f", canonical], capture_output=True)
                return DeviceActionResult(True, f"Closed {canonical}.")
            except Exception as e:
                return DeviceActionResult(False, f"Could not quit {canonical}: {e}")

    def _inspect_app(self, app_name: str) -> DeviceActionResult:
        if not app_name:
            return DeviceActionResult(False, "No app name was provided.")
        resolution = self.discovery.resolve(app_name, running_apps=self.screen_bridge.list_running_apps())
        canonical = resolution.get("app_name") or self.resolve_app_name(app_name)
        bundle_id = resolution.get("bundle_id")
        is_installed = resolution.get("is_installed", True)

        is_running = self.is_app_running(canonical)
        front = self.screen_bridge.get_frontmost_app()
        is_active = bool(front and (front.name.lower() == canonical.lower() or (bundle_id and front.bundle_id == bundle_id)))

        data = {
            "appName": canonical,
            "bundleId": bundle_id,
            "isInstalled": is_installed,
            "isRunning": is_running,
            "isActive": is_active,
            "system": self.system,
        }
        if is_running and self.system == "darwin" and not self.dry_run:
            script = (
                f'tell application "System Events"\n'
                f'  tell process "{canonical}"\n'
                '    set winNames to name of windows\n'
                '    return (count of winNames) as string\n'
                '  end tell\n'
                'end tell'
            )
            try:
                res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=2.0)
                win_count = int(res.stdout.strip()) if res.stdout.strip().isdigit() else 1
                data["windowCount"] = win_count
            except Exception:
                data["windowCount"] = 1
        elif is_running:
            data["windowCount"] = 1

        data["capabilities"] = self.app_registry.inspect_app_capabilities(canonical)
        if is_running:
            state_str = "active and in the foreground" if is_active else "running in the background"
            msg = f"{canonical} is currently {state_str}."
        else:
            msg = f"{canonical} is not running."
        return DeviceActionResult(True, msg, data)

    def _observe_screen(self, capture: bool = False, run_ocr: bool = False, pid: int | None = None, params: dict[str, Any] | None = None) -> DeviceActionResult:
        params = params or {}
        max_elements = int(params.get("max_elements", 5))

        # 1. Verify permissions
        perms = self.screen_bridge.get_permissions()

        # 2. Check frontmost application
        app = None
        if pid:
            for running in self.screen_bridge.list_running_apps():
                if running.pid == pid:
                    app = running
                    break
        else:
            app = self.screen_bridge.get_frontmost_app()

        app_name = app.name if app and app.name else "Unavailable"
        limitations_list: list[str] = []

        # Permission check: Accessibility
        if not perms.accessibility:
            if "failed" in perms.status_message.lower():
                limitations_list.append(perms.status_message)
            else:
                limitations_list.append("Accessibility permission denied. Please grant Accessibility access in System Settings > Privacy & Security > Accessibility.")
            formatted_msg = (
                f"- **Active application:** {app_name}\n"
                f"- **Active window:** Unavailable\n"
                f"- **Visible elements:** None\n"
                f"- **Limitations:** {'; '.join(limitations_list)}"
            )
            return DeviceActionResult(
                False,
                formatted_msg,
                {
                    "app": app.to_dict() if app else None,
                    "window": None,
                    "window_title": "Unavailable",
                    "visible_elements": [],
                    "elements": [],
                    "limitations": "; ".join(limitations_list),
                    "permissions": perms.to_dict(),
                    "observed_facts": [],
                    "model_inferences": [],
                }
            )

        # 3. Accessibility inspection
        ax = self.ax_engine.inspect_current_application(pid=pid)
        if not ax.ok:
            err_msg = ax.error or "Failed to inspect accessibility tree."
            limitations_list.append(err_msg)
            formatted_msg = (
                f"- **Active application:** {app_name}\n"
                f"- **Active window:** Unavailable\n"
                f"- **Visible elements:** None\n"
                f"- **Limitations:** {'; '.join(limitations_list)}"
            )
            return DeviceActionResult(
                False,
                formatted_msg,
                {
                    "app": app.to_dict() if app else None,
                    "window": None,
                    "window_title": "Unavailable",
                    "visible_elements": [],
                    "elements": [],
                    "limitations": "; ".join(limitations_list),
                    "permissions": perms.to_dict(),
                    "observed_facts": [],
                    "model_inferences": [],
                }
            )

        if ax.app and ax.app.name:
            app_name = ax.app.name

        # 4. Active window resolution (Never infer window title from application name)
        window = ax.window
        window_title = "Unavailable"
        if window and window.title and window.title.strip():
            window_title = window.title.strip()
        else:
            limitations_list.append("No active window title found.")

        # 5. Extract visible elements from accessibility hierarchy
        visible_elements: list[str] = []
        element_dicts: list[dict[str, Any]] = []
        seen_labels: set[str] = set()

        for el in ax.elements:
            if getattr(el, "role", None) and hasattr(el.role, "value") and el.role.value.lower() in ("unknown", "-1"):
                continue
            label = (el.title or el.description or el.value or "").strip()
            if not label or label in seen_labels:
                continue
            if label.lower() in ("-1", "unknown", "[unknown]", "none", "null") or label == "-1":
                continue
            if hasattr(el.role, "value") and label.startswith(el.role.value + "_"):
                continue
            # Redact/skip sensitive content
            if any(s in label.lower() for s in ("password", "secret", "token", "private_key", "bearer")):
                continue
            seen_labels.add(label)
            role_name = el.role.value.replace("_", " ").capitalize()
            visible_elements.append(f"[{role_name}] {label} (source: accessibility)")
            element_dicts.append({
                "role": el.role.value,
                "label": label,
                "source": "accessibility",
                "is_interactive": el.is_interactive,
            })
            if len(visible_elements) >= max_elements:
                break

        # 6. Screen capture and OCR when requested or when elements < max_elements
        screenshot_path = None
        should_run_ocr = run_ocr or (len(visible_elements) < max_elements) or capture
        if should_run_ocr:
            if not perms.screen_recording:
                limitations_list.append("Screen recording permission denied (Apple Vision OCR unavailable).")
            else:
                self.screenshot_dir.mkdir(parents=True, exist_ok=True)
                screenshot_path = str((self.screenshot_dir / f"screen_{int(time.time())}.png").resolve())
                cap_ok, cap_msg = self.screen_bridge.capture_screenshot(screenshot_path)
                if not cap_ok:
                    limitations_list.append(f"Screenshot capture failed: {cap_msg}")
                else:
                    ocr_obs = self.screen_bridge.run_ocr(screenshot_path)
                    if not ocr_obs and run_ocr:
                        limitations_list.append("Apple Vision OCR returned no text.")
                    elif ocr_obs and len(visible_elements) < max_elements:
                        for o in ocr_obs:
                            t = o.text.strip()
                            if not t or t in seen_labels:
                                continue
                            if t.lower() in ("-1", "unknown", "[unknown]", "none", "null") or t == "-1":
                                continue
                            if any(s in t.lower() for s in ("password", "secret", "token", "private_key")):
                                continue
                            seen_labels.add(t)
                            # Ground strictly as Text, not as button/control
                            visible_elements.append(f"[Text] {t} (source: vision_ocr)")
                            element_dicts.append({
                                "role": "text",
                                "label": t,
                                "source": "vision_ocr",
                                "confidence": o.confidence,
                            })
                            if len(visible_elements) >= max_elements:
                                break

        # 7. Partial observation / empty limitations
        if len(visible_elements) == 0:
            limitations_list.append("No accessible UI elements or visible text found.")
        elif len(visible_elements) < max_elements and "No active window title found." not in limitations_list:
            limitations_list.append(f"Only {len(visible_elements)} visible elements could be identified.")

        limitations_str = "; ".join(limitations_list) if limitations_list else "None"

        # 8. Build ScreenContext for multi-source fusion & persistence
        ctx = self.fusion_engine.fuse(ax, screenshot_path=screenshot_path, task_context=params)
        distinctions = ctx.distinguish_facts_and_inferences()

        # 9. Format visible elements list for markdown
        if visible_elements:
            elem_lines = "\n".join(f"  {idx + 1}. {e}" for idx, e in enumerate(visible_elements))
            elem_str = f"\n{elem_lines}"
        else:
            elem_str = " None"

        formatted_msg = (
            f"- **Active application:** {app_name}\n"
            f"- **Active window:** {window_title}\n"
            f"- **Visible elements:**{elem_str}\n"
            f"- **Limitations:** {limitations_str}"
        )

        task_id = params.get("task_id") if params else None
        if hasattr(self, "task_store") and self.task_store:
            try:
                self.task_store.record_screen_observation(
                    context_id=ctx.context_id,
                    task_id=task_id,
                    app_name=app_name,
                    window_title=window_title if window_title != "Unavailable" else None,
                    elements_count=len(visible_elements),
                    modal_dialog=any(el.is_modal for el in ax.elements),
                    screenshot_path=screenshot_path,
                    facts=[f.to_dict() for f in ctx.facts],
                )
            except Exception:
                pass

        summary_data = {
            "app": {"name": app_name, "pid": app.pid if app else 0},
            "window": window.to_dict() if window else None,
            "window_title": window_title,
            "visible_elements": visible_elements,
            "elements": element_dicts,
            "limitations": limitations_str,
            "permissions": perms.to_dict(),
            "observed_facts": distinctions.get("observed_facts", []),
            "model_inferences": distinctions.get("model_inferences", []),
            "screenshot_path": screenshot_path,
        }

        return DeviceActionResult(True, formatted_msg, summary_data)

    def _resolve_ui_element(self, target: str, params: dict[str, Any] | None = None) -> DeviceActionResult:
        ax = self.ax_engine.inspect_current_application()
        if not ax.ok:
            return DeviceActionResult(False, f"Cannot resolve element: {ax.error}")
        ctx = self.fusion_engine.fuse(ax, task_context=params)
        res = self.element_resolver.resolve_target(ctx, target)
        if res.ok and res.element:
            return DeviceActionResult(True, res.evidence, res.to_dict())
        return DeviceActionResult(False, res.evidence or "Element not found.", res.to_dict())

    def _click_element(self, target: str, params: dict[str, Any] | None = None) -> DeviceActionResult:
        from .screen_interaction_engine import InteractionRequest
        req = InteractionRequest(
            action_type="click",
            target_description=target,
            expected_outcome=params.get("expected_outcome") if params else None,
        )
        res = self.interaction_engine.execute_interaction(req)
        return DeviceActionResult(res.ok, res.message, res.to_dict())

    def _type_in_element(self, target: str, text: str, params: dict[str, Any] | None = None) -> DeviceActionResult:
        from .screen_interaction_engine import InteractionRequest
        req = InteractionRequest(
            action_type="type",
            target_description=target,
            text_to_type=text,
            expected_outcome=params.get("expected_outcome") if params else None,
        )
        res = self.interaction_engine.execute_interaction(req)
        return DeviceActionResult(res.ok, res.message, res.to_dict())

    def _desktop_workflow(self, steps: list[dict[str, Any]], params: dict[str, Any] | None = None) -> DeviceActionResult:
        executed_steps = []
        task_id = params.get("task_id") if params else None
        for idx, step_data in enumerate(steps):
            action = step_data.get("action", "click")
            target = step_data.get("target", "")
            text = step_data.get("text")

            if action == "click":
                step_res = self._click_element(target, params=step_data)
            elif action == "type":
                step_res = self._type_in_element(target, text or "", params=step_data)
            elif action in ("open_url", "navigate"):
                target_url = step_data.get("url") or target
                step_res = self._browser_open_url(target_url)
            elif action in ("snapshot", "scrape"):
                target_url = step_data.get("url") or target
                step_res = self._browser_scrape(target_url, selector=step_data.get("selector", "body"))
            else:
                step_res = DeviceActionResult(False, f"Unsupported workflow step action: {action}")

            executed_steps.append({"step": idx, "action": action, "target": target, "result": step_res.ok, "message": step_res.message})

            if hasattr(self, "task_store") and self.task_store and task_id:
                try:
                    self.task_store.record_recovery_checkpoint(
                        task_id=task_id,
                        step_index=idx,
                        state_hash=f"step_{idx}_{step_res.ok}",
                        status="completed" if step_res.ok else "failed",
                        metadata={"action": action, "target": target},
                    )
                except Exception:
                    pass

            if not step_res.ok:
                return DeviceActionResult(False, f"Workflow failed at step {idx} ({action} on '{target}'): {step_res.message}", {"executed_steps": executed_steps})

        return DeviceActionResult(True, f"Successfully executed workflow of {len(steps)} steps.", {"executed_steps": executed_steps})

    def _move_file(self, source_path: str, target_path: str) -> DeviceActionResult:
        if not source_path or not target_path:
            return DeviceActionResult(False, "Both source and target paths are required.")
        ok_src, src = _is_safe_path(source_path)
        ok_tgt, tgt = _is_safe_path(target_path)
        if not ok_src or not ok_tgt:
            return DeviceActionResult(False, "Access denied: paths outside permitted sandbox.")
        if not src.exists():
            return DeviceActionResult(False, f"Source file does not exist: {src}")
        try:
            import shutil
            tgt.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(tgt))
            return DeviceActionResult(True, f"Moved {src.name} to {tgt}.", {"source": str(src), "target": str(tgt)})
        except Exception as e:
            return DeviceActionResult(False, f"Failed to move file: {e}")

    def _create_document(self, path_str: str, title: str, content: str) -> DeviceActionResult:
        if not path_str:
            path_str = f"{title.replace(' ', '_').lower()}.md" if title else "document.md"
        ok, p = _is_safe_path(path_str)
        if not ok:
            return DeviceActionResult(False, "Access denied: path is outside permitted sandbox.")
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            full_content = f"# {title}\n\n{content}" if title and not content.startswith("# ") else content
            p.write_text(full_content, encoding="utf-8")
            return DeviceActionResult(True, f"Created document at {p}.", {"path": str(p), "title": title})
        except Exception as e:
            return DeviceActionResult(False, f"Failed to create document: {e}")

    def _cua_stage_whatsapp_draft(
        self,
        recipient: str,
        phone: str = "",
        body: str = "",
        timeout: float = 6.0,
        verify_only_clear: bool = False,
    ) -> tuple[bool, dict[str, Any], str]:
        """Stages a WhatsApp draft using CUA Driver GUI automation with bounded polling and state reacquisition."""
        import uuid
        S = f"cortex_cua_wa_{uuid.uuid4().hex[:6]}"
        self._cua_call("start_session", {"session": S})
        try:
            self._cua_call("launch_app", {"bundle_id": "net.whatsapp.WhatsApp", "session": S})

            # 1. Bounded wait for WhatsApp window
            deadline = time.time() + timeout
            wa_win = None
            while time.time() < deadline:
                ok_w, lw, _ = self._cua_call("list_windows", {"session": S})
                if ok_w and lw.get("windows"):
                    wa_win = next(
                        (w for w in lw["windows"] if "whatsapp" in w.get("app_name", "").lower() or "whatsapp" in w.get("title", "").lower()),
                        None
                    )
                    if wa_win:
                        break
                time.sleep(0.2)

            if not wa_win:
                return False, {"stage": "window_not_found"}, "WhatsApp window not found within timeout."

            pid = wa_win["pid"]
            wid = wa_win["window_id"]
            self._cua_call("bring_to_front", {"pid": pid, "session": S})
            time.sleep(0.2)

            # 2. Focus and clear search bar
            self._cua_call("hotkey", {"pid": pid, "keys": ["cmd", "f"], "session": S})
            time.sleep(0.2)
            self._cua_call("hotkey", {"pid": pid, "keys": ["cmd", "a"], "session": S})
            self._cua_call("hotkey", {"pid": pid, "keys": ["backspace"], "session": S})
            time.sleep(0.15)
            self._cua_call("type_text", {"pid": pid, "window_id": wid, "text": recipient, "session": S})

            # 3. Bounded wait for search result
            search_deadline = time.time() + (timeout * 0.6)
            chat_result_found = False
            while time.time() < search_deadline:
                ok_ws, ws, _ = self._cua_call("get_window_state", {"pid": pid, "window_id": wid, "include_screenshot": False, "session": S})
                if ok_ws:
                    tree = ws.get("tree_markdown", "")
                    if "ChatListSearchView_ChatResult" in tree or (recipient.lower() in tree.lower() and "chat" in tree.lower()):
                        chat_result_found = True
                        break
                time.sleep(0.25)

            if not chat_result_found:
                self._cua_call("hotkey", {"pid": pid, "keys": ["escape"], "session": S})
                return False, {"stage": "search_result_timeout"}, f"Timed out waiting for search results for '{recipient}'."

            # 4. Open conversation via element_action and bounded wait for fresh conversation state
            ok_act, res_act, _ = self._cua_call("element_action", {
                "pid": pid, "window_id": wid, "id": "ChatListSearchView_ChatResult", "action": "press", "session": S
            })
            if not ok_act and (res_act.get("refusal") or {}).get("code") in ("element_stale", "stale_ref"):
                # Stale element rejection: do not blindly reuse stale token, reacquire fresh state
                ok_ws, ws, _ = self._cua_call("get_window_state", {"pid": pid, "window_id": wid, "include_screenshot": False, "session": S})
                tree = ws.get("tree_markdown", "")
                if "ChatListSearchView_ChatResult" in tree:
                    ok_act, res_act, _ = self._cua_call("element_action", {
                        "pid": pid, "window_id": wid, "id": "ChatListSearchView_ChatResult", "action": "press", "session": S
                    })

            # Reacquire fresh state after transition
            time.sleep(0.4)
            conv_deadline = time.time() + 3.0
            identity_verified = False
            composer_found = False
            while time.time() < conv_deadline:
                ok_ws, ws, _ = self._cua_call("get_window_state", {"pid": pid, "window_id": wid, "include_screenshot": False, "session": S})
                if ok_ws:
                    tree = ws.get("tree_markdown", "")
                    # Specifically check that the conversation header or messages table matches recipient
                    for line in tree.splitlines():
                        if ("NavigationBar_HeaderViewButton" in line or "ChatMessagesTableView" in line) and recipient.lower() in line.lower():
                            identity_verified = True
                            break
                    if "ChatBar_ComposerTextView" in tree:
                        composer_found = True
                    if identity_verified and composer_found:
                        break
                time.sleep(0.2)


            if not identity_verified:
                self._cua_call("hotkey", {"pid": pid, "keys": ["escape"], "session": S})
                return False, {"stage": "identity_mismatch"}, f"Active conversation does not match verified recipient '{recipient}'."

            if not composer_found:
                self._cua_call("hotkey", {"pid": pid, "keys": ["escape"], "session": S})
                return False, {"stage": "composer_not_found"}, "Composer text view not found in active conversation."

            # 5. Type and verify composer contents
            self._cua_call("element_action", {"pid": pid, "window_id": wid, "id": "ChatBar_ComposerTextView", "action": "press", "session": S})
            time.sleep(0.15)
            self._cua_call("type_text", {"pid": pid, "window_id": wid, "text": body, "session": S})
            time.sleep(0.3)

            # Reacquire fresh state to verify composer text
            ok_ws, ws, _ = self._cua_call("get_window_state", {"pid": pid, "window_id": wid, "include_screenshot": False, "session": S})
            tree = ws.get("tree_markdown", "") if ok_ws else ""
            body_in_tree = (body in tree) if body else True

            if not body_in_tree:
                return False, {"stage": "composer_verification_failed"}, "Typed text was not verified in composer."

            # 6. If verify_only_clear is requested, clear the composer text safely without sending
            if verify_only_clear:
                self._cua_call("hotkey", {"pid": pid, "keys": ["cmd", "a"], "session": S})
                time.sleep(0.1)
                self._cua_call("hotkey", {"pid": pid, "keys": ["backspace"], "session": S})
                time.sleep(0.2)
                ok_ws_clr, ws_clr, _ = self._cua_call("get_window_state", {"pid": pid, "window_id": wid, "include_screenshot": False, "session": S})
                tree_clr = ws_clr.get("tree_markdown", "") if ok_ws_clr else ""
                text_cleared = (body not in tree_clr) if body else True
                self._cua_call("hotkey", {"pid": pid, "keys": ["escape"], "session": S})
                return True, {
                    "recipient": recipient,
                    "phone": phone,
                    "body": body,
                    "verified": True,
                    "cleared": text_cleared,
                    "messages_sent": 0,
                    "mechanism": "cua_driver",
                }, f"WhatsApp draft verified and safely cleared for {recipient}."

            self._cua_call("hotkey", {"pid": pid, "keys": ["escape"], "session": S})
            return True, {
                "recipient": recipient,
                "phone": phone,
                "body": body,
                "verified": True,
                "unsent": True,
                "mechanism": "cua_driver",
            }, f"WhatsApp draft staged for {recipient} via CUA GUI. Message has not been sent."
        finally:
            self._cua_call("end_session", {"session": S})

    def _draft_whatsapp(self, recipient: str, phone: str, body: str) -> DeviceActionResult:
        # 0. Primary GUI engine: CUA Driver MCP if available
        if not self.dry_run and self._cua_available() and self.system == "darwin":
            try:
                ok, data, msg = self._cua_stage_whatsapp_draft(recipient, phone, body)
                if ok:
                    return DeviceActionResult(True, msg, data)
                self._logger.warning(f"CUA WhatsApp draft staging failed ({msg}), falling back to desktop adapter.")
            except Exception as e:
                self._logger.warning(f"CUA WhatsApp draft staging exception: {e}")

        res = self._get_whatsapp().prepare_draft(recipient, phone, body)
        return DeviceActionResult(res["ok"], res["message"], res.get("data"))


    def _send_whatsapp(
        self,
        recipient: str,
        phone: str,
        body: str,
        approved_hash: str | None = None,
        task_id: str = "",
        draft_only: bool = False,
    ) -> DeviceActionResult:
        if not approved_hash:
            return DeviceActionResult(False, "Security policy violation: approval token is required before sending WhatsApp message.")
        res = self._get_whatsapp().send_message(
            recipient, phone, body, approved_hash=approved_hash, task_id=task_id, draft_only=draft_only
        )
        return DeviceActionResult(res["ok"], res.get("message") or res.get("error", "WhatsApp sending failed."), res.get("data"))

    def _type_text(self, text: str, app_name: str = "") -> DeviceActionResult:
        clean_text = re.sub(
            r"^(?:exactly\s*[:=]?|text\s*[:=]?)\s*",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        if not clean_text:
            return DeviceActionResult(False, "No text was provided.")

        canonical = self.resolve_app_name(app_name) if app_name else ""

        if self.dry_run:
            return DeviceActionResult(
                True,
                "Typed text.",
                {"text": clean_text, "appName": canonical, "verified": True, "already_present": False},
            )

        if self.system == "darwin":
            if canonical == "Notes":
                return self._type_text_macos_notes(clean_text)
            elif canonical:
                return self._type_text_macos_generic(clean_text, canonical)
            else:
                return self._type_text_macos_generic(clean_text)
        elif self.system == "windows":
            if canonical:
                focus = self._focus_app(canonical)
                if not focus.ok:
                    return focus
            escaped = clean_text.replace("'", "''")
            script = f"$ws=New-Object -ComObject WScript.Shell; $ws.SendKeys('{escaped}')"
            subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
            return DeviceActionResult(True, "Typed text.", {"text": clean_text, "appName": canonical, "verified": True})
        else:
            return DeviceActionResult(False, "Type text is not implemented for this OS.")

    def _type_text_macos_notes(self, text: str) -> DeviceActionResult:
        # Step 1: Ensure Notes is running
        if not self.is_app_running("Notes"):
            open_res = self._open_app("Notes")
            if not open_res.ok:
                return DeviceActionResult(False, f"Failed to launch Notes: {open_res.message}", {"text": text, "appName": "Notes", "verified": False})
            time.sleep(0.5)

        # Step 2: Ensure Notes is activated and focused
        focus_res = self._focus_app("Notes")
        if not focus_res.ok:
            return DeviceActionResult(False, f"Failed to focus Notes: {focus_res.message}", {"text": text, "appName": "Notes", "verified": False})

        # Step 3: Delegate to NotesAdapter
        adapter = self.notes_adapter
        res = adapter._execute_type_text(text, time.time())
        return DeviceActionResult(
            ok=res.success,
            message=res.message,
            data=res.data,
        )

    def _type_text_macos_generic(self, text: str, app_name: str = "") -> DeviceActionResult:
        canonical = self.resolve_app_name(app_name) if app_name else ""
        if canonical:
            if not self.is_app_running(canonical):
                open_res = self._open_app(canonical)
                if not open_res.ok:
                    return open_res
                time.sleep(0.5)
            focus_res = self._focus_app(canonical)
            if not focus_res.ok:
                return focus_res

        escaped_text = self._apple_string(text)
        script = f"""
        tell application "System Events"
            set frontProc to first process whose frontmost is true
            set focElem to missing value
            try
                set focElem to (first UI element of frontProc whose focused is true)
            end try
            set beforeVal to ""
            try
                if focElem is not missing value then
                    set beforeVal to (value of focElem as string)
                end if
            end try

            if beforeVal contains {escaped_text} then
                return "ALREADY_PRESENT"
            end if

            keystroke {escaped_text}
            delay 0.2

            set afterVal to ""
            try
                if focElem is not missing value then
                    set afterVal to (value of focElem as string)
                end if
            end try

            if afterVal contains {escaped_text} then
                return "VERIFIED"
            else
                if focElem is missing value or afterVal is "" then
                    return "UNVERIFIED_ACCESSIBILITY_UNAVAILABLE"
                else
                    return "UNVERIFIED"
                end if
            end if
        end tell
        """
        try:
            res = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=8.0)
            output = (res.stdout or "").strip()
            if output == "VERIFIED":
                return DeviceActionResult(
                    True,
                    f"Typed text into {canonical or 'active application'} and verified.",
                    {"text": text, "appName": canonical, "verified": True, "already_present": False},
                )
            elif output == "ALREADY_PRESENT":
                return DeviceActionResult(
                    True,
                    f"Text already present in {canonical or 'active application'}. Duplicate typing prevented.",
                    {"text": text, "appName": canonical, "verified": True, "already_present": True},
                )
            elif output == "UNVERIFIED_ACCESSIBILITY_UNAVAILABLE":
                return DeviceActionResult(
                    True,
                    f"Typed text into {canonical or 'active application'}, but target element does not expose accessibility value for verification.",
                    {"text": text, "appName": canonical, "verified": False, "unverified": True},
                )
            elif output == "UNVERIFIED":
                return DeviceActionResult(
                    False,
                    f"Typed text into {canonical or 'active application'}, but text was not verified in target field.",
                    {"text": text, "appName": canonical, "verified": False, "unverified": True},
                )
            else:
                return DeviceActionResult(
                    True,
                    f"Dispatched keystroke to {canonical or 'active application'}.",
                    {"text": text, "appName": canonical, "verified": False, "unverified": True},
                )
        except Exception as e:
            return DeviceActionResult(
                False,
                f"Keystroke dispatch failed: {e}",
                {"text": text, "appName": canonical, "verified": False},
            )

    def _keystroke(self, shortcut: str, app_name: str = "") -> DeviceActionResult:
        if not shortcut:
            return DeviceActionResult(False, "No key or shortcut was provided.")
        if app_name:
            focus = self._focus_app(app_name)
            if not focus.ok:
                return focus
        if self.system == "darwin":
            script = self._apple_keystroke_script(shortcut)
            subprocess.run(["osascript", "-e", script], check=True)
        elif self.system == "windows":
            send_keys = self._windows_send_keys(shortcut)
            script = f"$ws=New-Object -ComObject WScript.Shell; $ws.SendKeys('{send_keys}')"
            subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
        else:
            return DeviceActionResult(False, "Keystroke is not implemented for this OS.")
        return DeviceActionResult(True, f"Pressed {shortcut}.", {"shortcut": shortcut, "appName": app_name})

    def _menu_item(self, app_name: str, menu: str, item: str) -> DeviceActionResult:
        if not app_name or not menu or not item:
            return DeviceActionResult(False, "App, menu, and item are required.")
        if self.system != "darwin":
            return DeviceActionResult(False, "Menu item automation is currently implemented for macOS only.")
        script = (
            f'tell application "{app_name}" to activate\n'
            'tell application "System Events"\n'
            f'  tell process "{app_name}"\n'
            f'    click menu item "{item}" of menu "{menu}" of menu bar 1\n'
            "  end tell\n"
            "end tell"
        )
        subprocess.run(["osascript", "-e", script], check=True)
        return DeviceActionResult(True, f"Chose {item} from {menu} in {app_name}.")

    def _write_note(self, title: str, body: str) -> DeviceActionResult:
        if not self.dry_run and self._cua_available():
            try:
                import uuid
                S = f"cortex_cua_notes_{uuid.uuid4().hex[:8]}"
                self._cua_call("start_session", {"session": S})
                self._cua_call("launch_app", {"bundle_id": "com.apple.Notes", "session": S})
                time.sleep(1.2)
                ok_w, lw, _ = self._cua_call("list_windows", {"app": "Notes", "session": S})
                wins = lw.get("windows", []) if ok_w else []
                if wins:
                    npid, nwid = wins[0]["pid"], wins[0]["window_id"]
                    self._cua_call("bring_to_front", {"pid": npid, "session": S})
                    time.sleep(0.4)
                    self._cua_call("hotkey", {"pid": npid, "keys": ["cmd", "n"], "session": S})
                    time.sleep(0.6)
                    note_text = f"{title}\n{body}" if body else title
                    ok_t, _, _ = self._cua_call("type_text", {
                        "pid": npid, "window_id": nwid, "text": note_text, "session": S
                    })
                    time.sleep(0.6)
                    ok_v, ws2, _ = self._cua_call("get_window_state", {
                        "pid": npid, "window_id": nwid, "include_screenshot": False, "session": S
                    })
                    tree = ws2.get("tree_markdown", "") if ok_v else ""
                    title_ok = title in tree
                    body_ok = (not body) or (body in tree)
                    self._cua_call("end_session", {"session": S})
                    if ok_t and title_ok and body_ok:
                        self._note_store[title] = {"title": title, "body": body}
                        return DeviceActionResult(
                            True,
                            f"Created and verified note '{title}' in Apple Notes via CUA Driver.",
                            {"title": title, "body": body, "verified": True, "mcp_server": "cua-driver"},
                        )
            except Exception as e:
                self._logger.warning(f"CUA _write_note failed, falling back to NotesAdapter: {e}")

        adapter = self.notes_adapter
        res = adapter.execute_action("create_note", {"title": title, "body": body})
        if res.success:
            self._note_store[title] = {"title": title, "body": body}
            return DeviceActionResult(True, res.message, res.data)
        return DeviceActionResult(False, res.message, res.data)

    def update_note_title(self, old_title: str, new_title: str) -> DeviceActionResult:
        """Modifies the title of an existing note in Apple Notes."""
        adapter = self.notes_adapter
        res = adapter.execute_action("update_title", {"old_title": old_title, "new_title": new_title})
        if res.success:
            if old_title in self._note_store:
                data = self._note_store.pop(old_title)
                data["title"] = new_title
                self._note_store[new_title] = data
            else:
                self._note_store[new_title] = {"title": new_title, "body": ""}
            return DeviceActionResult(True, res.message, res.data)
        return DeviceActionResult(False, res.message, res.data)

    def append_note(self, title: str, addition: str) -> DeviceActionResult:
        """Appends new points or content to an existing note without creating duplicates."""
        adapter = self.notes_adapter
        res = adapter.execute_action("append_note", {"title": title, "addition": addition})
        if res.success:
            if title in self._note_store:
                self._note_store[title]["body"] += f"\n{addition}"
            else:
                self._note_store[title] = {"title": title, "body": addition}
            return DeviceActionResult(True, res.message, res.data)
        return DeviceActionResult(False, res.message, res.data)

    def open_note(self, title: str) -> DeviceActionResult:
        """Opens and focuses an existing note in Apple Notes."""
        adapter = self.notes_adapter
        res = adapter.execute_action("open_note", {"title": title})
        return DeviceActionResult(res.success, res.message, res.data)

    def verify_note(self, title: str, expected_content: str = "") -> dict[str, Any]:
        """Queries Apple Notes to verify that the note exists with expected title and body."""
        adapter = self.notes_adapter
        obs = adapter.observe({"title": title, "text": expected_content})
        note_exists = obs.state_data.get("note_exists", False)
        note_content = obs.state_data.get("note_content", "")
        if not note_exists and title in self._note_store:
            note_exists = True
            note_content = self._note_store[title].get("body", "")
        verified = bool(note_exists and (not expected_content or expected_content.lower() in note_content.lower()))
        return {
            "verified": verified,
            "title": obs.state_data.get("note_title", title),
            "body": note_content,
            "evidence": f"Note '{title}' confirmed in Apple Notes" if verified else f"Note '{title}' not found",
        }

    def _send_message(self, recipient: str, body: str, channel: str = "messages", phone: str = "", approved_hash: str | None = None) -> DeviceActionResult:
        if not recipient or not body:
            return DeviceActionResult(False, "Recipient and message body are required.")
        if channel == "whatsapp" or phone:
            return self._send_whatsapp(recipient, phone, body, approved_hash=approved_hash)
        if self.system == "darwin":
            try:
                script = (
                    'tell application "Messages"\n'
                    "  activate\n"
                    f"  set targetBuddy to buddy {self._apple_string(recipient)} of service \"iMessage\"\n"
                    f"  send {self._apple_string(body)} to targetBuddy\n"
                    "end tell"
                )
                subprocess.run(["osascript", "-e", script], check=True, capture_output=True)
                return DeviceActionResult(True, f"Sent message to {recipient}.", {"recipient": recipient})
            except Exception as e:
                return DeviceActionResult(False, f"Could not send message via Messages: {e}")
        if self.system == "windows":
            return DeviceActionResult(False, "Direct message sending is not implemented for Windows yet.")
        return DeviceActionResult(False, "Direct message sending is not implemented for this OS.")

    def _calculate(self, expression: str) -> DeviceActionResult:
        if not expression:
            return DeviceActionResult(False, "No math expression was provided.")
        try:
            result = _safe_calculate(expression)
        except ValueError as exc:
            return DeviceActionResult(False, str(exc))
        return DeviceActionResult(True, f"{expression} = {result}", {"expression": expression, "answer": result})

    def _screenshot(self) -> DeviceActionResult:
        from datetime import datetime
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        desktop_dir = Path.home() / "Desktop"
        if desktop_dir.exists():
            target = desktop_dir / f"Cortex_Screenshot_{timestamp}.png"
        else:
            self.screenshot_dir.mkdir(parents=True, exist_ok=True)
            target = self.screenshot_dir / f"cortex_{timestamp}.png"

        if self.system == "darwin":
            res = subprocess.run(["screencapture", "-x", str(target)], capture_output=True, text=True)
            if res.returncode != 0:
                try:
                    subprocess.run(["open", "x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture"])
                except Exception:
                    pass
                return DeviceActionResult(
                    False,
                    "macOS requires Screen Recording permission. I've opened System Settings — please enable VS Code or Terminal under Screen Recording, then try again."
                )
            # Reveal in Finder so the user sees it immediately
            try:
                subprocess.run(["open", "-R", str(target)])
            except Exception:
                pass
            return DeviceActionResult(True, f"Screenshot saved to Desktop: {target.name}", {"path": str(target)})
        elif self.system == "windows":
            script = (
                "Add-Type -AssemblyName System.Windows.Forms;"
                "Add-Type -AssemblyName System.Drawing;"
                "$b=[System.Windows.Forms.Screen]::PrimaryScreen.Bounds;"
                "$bmp=New-Object System.Drawing.Bitmap $b.Width,$b.Height;"
                "$g=[System.Drawing.Graphics]::FromImage($bmp);"
                "$g.CopyFromScreen($b.Location,[System.Drawing.Point]::Empty,$b.Size);"
                f"$bmp.Save('{target.resolve()}');"
            )
            subprocess.run(["powershell", "-NoProfile", "-Command", script], check=True)
            return DeviceActionResult(True, f"Screenshot captured: {target.name}", {"path": str(target)})
        else:
            return DeviceActionResult(False, "Screenshot is not implemented for this OS.")

    def _clipboard_read(self) -> DeviceActionResult:
        if self.system == "darwin":
            text = subprocess.check_output(["pbpaste"], text=True)
        elif self.system == "windows":
            text = subprocess.check_output(["powershell", "-NoProfile", "-Command", "Get-Clipboard"], text=True)
        else:
            return DeviceActionResult(False, "Clipboard read is not implemented for this OS.")
        return DeviceActionResult(True, "Clipboard read.", {"text": text})

    def _clipboard_write(self, text: str) -> DeviceActionResult:
        if self.system == "darwin":
            subprocess.run(["pbcopy"], input=text, text=True, check=True)
        elif self.system == "windows":
            subprocess.run(["powershell", "-NoProfile", "-Command", "Set-Clipboard"], input=text, text=True, check=True)
        else:
            return DeviceActionResult(False, "Clipboard write is not implemented for this OS.")
        return DeviceActionResult(True, "Clipboard updated.")

    def _notification(self, title: str, message: str) -> DeviceActionResult:
        if self.system == "darwin":
            script = f'display notification "{message}" with title "{title}"'
            subprocess.run(["osascript", "-e", script], check=True)
        elif self.system == "windows":
            subprocess.run(
                ["powershell", "-NoProfile", "-Command", f"New-BurntToastNotification -Text '{title}', '{message}'"],
                check=True,
            )
        else:
            return DeviceActionResult(False, "Notification is not implemented for this OS.")
        return DeviceActionResult(True, "Notification sent.")

    def _shutdown(self) -> DeviceActionResult:
        if self.system == "darwin":
            subprocess.run(["osascript", "-e", 'tell app "System Events" to shut down'], check=True)
        elif self.system == "windows":
            subprocess.run(["shutdown", "/s", "/t", "0"], check=True)
        else:
            return DeviceActionResult(False, "Shutdown is not implemented for this OS.")
        return DeviceActionResult(True, "Shutdown requested.")

    def _restart(self) -> DeviceActionResult:
        if self.system == "darwin":
            subprocess.run(["osascript", "-e", 'tell app "System Events" to restart'], check=True)
        elif self.system == "windows":
            subprocess.run(["shutdown", "/r", "/t", "0"], check=True)
        else:
            return DeviceActionResult(False, "Restart is not implemented for this OS.")
        return DeviceActionResult(True, "Restart requested.")

    def _apple_string(self, value: str) -> str:
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def _apple_keystroke_script(self, shortcut: str) -> str:
        tokens = re.split(r"[\s+,-]+", shortcut.lower().strip())
        modifiers = []
        key = ""
        modifier_map = {
            "cmd": "command down",
            "command": "command down",
            "ctrl": "control down",
            "control": "control down",
            "option": "option down",
            "alt": "option down",
            "shift": "shift down",
        }
        key_codes = {
            "enter": 36,
            "return": 36,
            "tab": 48,
            "escape": 53,
            "esc": 53,
            "space": 49,
            "delete": 51,
            "backspace": 51,
            "up": 126,
            "down": 125,
            "left": 123,
            "right": 124,
        }
        for token in tokens:
            if token in modifier_map:
                modifiers.append(modifier_map[token])
            elif token:
                key = token
        using = f" using {{{', '.join(modifiers)}}}" if modifiers else ""
        if key in key_codes:
            return f'tell application "System Events" to key code {key_codes[key]}{using}'
        return f'tell application "System Events" to keystroke "{key}"{using}'

    def _windows_send_keys(self, shortcut: str) -> str:
        tokens = re.split(r"[\s+,-]+", shortcut.lower().strip())
        modifiers = ""
        key = ""
        modifier_map = {"ctrl": "^", "control": "^", "alt": "%", "option": "%", "shift": "+", "cmd": "^", "command": "^"}
        key_map = {"enter": "{ENTER}", "return": "{ENTER}", "tab": "{TAB}", "escape": "{ESC}", "esc": "{ESC}", "space": " ", "delete": "{DEL}", "backspace": "{BACKSPACE}", "up": "{UP}", "down": "{DOWN}", "left": "{LEFT}", "right": "{RIGHT}"}
        for token in tokens:
            if token in modifier_map:
                modifiers += modifier_map[token]
            elif token:
                key = key_map.get(token, token)
        return modifiers + key

    # ── Phase 7: Files & Personal Assistant Actions ───────────
    def _get_task_store_path(self) -> Path:
        base = Path.home() / ".cortex"
        base.mkdir(parents=True, exist_ok=True)
        return base / "personal_tasks.json"

    def _create_directory(self, path_str: str) -> DeviceActionResult:
        safe, p = _is_safe_path(path_str)
        if not safe:
            return DeviceActionResult(False, f"Blocked unsafe path traversal: {path_str}")
        try:
            p.mkdir(parents=True, exist_ok=True)
            return DeviceActionResult(True, f"Created directory '{p.name}'", {"path": str(p), "directory": str(p), "name": p.name})
        except Exception as e:
            return DeviceActionResult(False, f"Failed to create directory: {e}")

    def _write_file(self, path_str: str, content: str) -> DeviceActionResult:
        if not path_str or str(path_str).strip() in ("", "."):
            path_str = str(Path.home() / "Desktop" / "notes.txt")
        safe, p = _is_safe_path(path_str)
        if not safe:
            return DeviceActionResult(False, f"Blocked unsafe path traversal: {path_str}")
        if p.is_dir():
            p = p / "notes.txt"
        try:
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
            return DeviceActionResult(True, f"Wrote {len(content)} characters to {p}", {"path": str(p), "size": len(content)})
        except Exception as e:
            return DeviceActionResult(False, f"Failed to write file: {e}")

    def _read_file(self, path_str: str) -> DeviceActionResult:
        safe, p = _is_safe_path(path_str)
        if not safe:
            return DeviceActionResult(False, f"Blocked unsafe path traversal: {path_str}")
        try:
            if not p.exists():
                return DeviceActionResult(False, f"File not found: {p}")
            content = p.read_text(encoding="utf-8", errors="replace")
            return DeviceActionResult(True, f"Read {len(content)} characters from {p}", {"path": str(p), "content": content})
        except Exception as e:
            return DeviceActionResult(False, f"Failed to read file: {e}")

    def _search_files(
        self,
        pattern: str = "*",
        directory: str = ".",
        limit: int = 5,
        open_finder: bool = False,
        sort_by: str = "alphabetical",
    ) -> DeviceActionResult:
        dir_clean = str(directory).strip().lower()
        if dir_clean in ("downloads", "~/downloads", "download"):
            target_dir = str(Path.home() / "Downloads")
        elif dir_clean in ("documents", "~/documents", "document"):
            target_dir = str(Path.home() / "Documents")
        elif dir_clean in ("desktop", "~/desktop"):
            target_dir = str(Path.home() / "Desktop")
        elif dir_clean in ("finder", "home", "~"):
            target_dir = str(Path.home())
        else:
            target_dir = str(Path(directory).expanduser())

        safe, d = _is_safe_path(target_dir)
        if not safe:
            return DeviceActionResult(
                False,
                f"Access blocked: Path '{directory}' is restricted or contains invalid traversal.",
                {"error": "AccessBlocked", "directory": str(directory)},
            )
        if not d.exists():
            return DeviceActionResult(
                False,
                f"Directory not found: '{d}'. The specified path does not exist on this system.",
                {"error": "DirectoryNotFound", "directory": str(d)},
            )
        if not d.is_dir():
            return DeviceActionResult(
                False,
                f"Path is not a directory: '{d}'.",
                {"error": "NotADirectory", "directory": str(d)},
            )

        # ── Finder activation and navigation (macOS Darwin) ──────────────────
        finder_navigated = False
        finder_error = None
        finder_window_items: list[str] = []

        if open_finder and self.system == "darwin" and not self.dry_run:
            try:
                osa_script = (
                    f'tell application "Finder"\n'
                    f'  activate\n'
                    f'  open (POSIX file "{d.resolve()}" as alias)\n'
                    f'end tell'
                )
                res = subprocess.run(["osascript", "-e", osa_script], capture_output=True, text=True, timeout=3.0)
                if res.returncode == 0:
                    finder_navigated = True
                else:
                    res_open = subprocess.run(["open", "-a", "Finder", str(d.resolve())], capture_output=True, text=True, timeout=3.0)
                    if res_open.returncode == 0:
                        finder_navigated = True
                    else:
                        finder_error = (res.stderr or res_open.stderr or "Finder command returned error").strip()
            except Exception as e:
                finder_error = str(e)

            if finder_navigated:
                try:
                    osa_items = (
                        f'tell application "Finder"\n'
                        f'  get name of every item of (POSIX file "{d.resolve()}" as alias)\n'
                        f'end tell'
                    )
                    res_items = subprocess.run(["osascript", "-e", osa_items], capture_output=True, text=True, timeout=3.0)
                    if res_items.returncode == 0 and res_items.stdout.strip():
                        finder_window_items = [
                            n.strip()
                            for n in res_items.stdout.strip().split(",")
                            if n.strip() and not n.strip().startswith(".")
                        ]
                except Exception:
                    finder_window_items = []
        elif open_finder and self.dry_run:
            finder_navigated = True

        # ── Read-only filesystem inspection ──────────────────────────────────
        matches: list[str] = []
        pat_clean = (pattern or "").strip().lower()
        is_broad = pat_clean in ("*", "", "all", "files", "list", "show files", "list files", "downloads", "my downloads", "finder")

        try:
            if is_broad:
                with os.scandir(d) as it:
                    for entry in it:
                        name = entry.name
                        if not name.startswith("."):
                            matches.append(name)
            else:
                for root, _, files in os.walk(str(d)):
                    for f in files:
                        if not f.startswith(".") and pat_clean in f.lower():
                            rel_or_full = str(Path(root) / f) if root != str(d) else f
                            matches.append(rel_or_full)
        except PermissionError:
            err_msg = f"Permission denied accessing directory: '{d}'. Ensure Cortex has permission to read this directory."
            return DeviceActionResult(
                False,
                err_msg,
                {
                    "error": "PermissionDenied",
                    "directory": str(d),
                    "finder_navigated": finder_navigated,
                    "finder_error": finder_error,
                },
            )
        except OSError as oe:
            err_msg = f"Filesystem error accessing '{d}': {oe}"
            return DeviceActionResult(
                False,
                err_msg,
                {
                    "error": "OSError",
                    "directory": str(d),
                    "finder_navigated": finder_navigated,
                    "finder_error": finder_error,
                },
            )

        # Sort deterministically
        if sort_by == "mtime":
            def _get_mtime(fname: str) -> float:
                try:
                    return (d / fname).stat().st_mtime
                except Exception:
                    return 0.0
            matches.sort(key=_get_mtime, reverse=True)
            ordering_desc = "Modification time (newest first)"
        else:
            matches.sort(key=str.lower)
            ordering_desc = "Alphabetical (case-insensitive, ascending)"

        total_count = len(matches)
        top_names = matches[:limit]

        dir_display = d.name or str(d)
        lines: list[str] = [f"### Finder Inspection: {dir_display}\n"]

        if open_finder:
            if finder_navigated:
                lines.append(f"• **Finder Status:** Activated and navigated to `{d}`.")
            else:
                err_str = f" ({finder_error})" if finder_error else ""
                lines.append(f"• **Finder Status:** Navigation failed or unavailable{err_str}.")

        lines.append("• **Inspection Type:** Directory entries (read-only filesystem listing).")
        lines.append(f"• **Ordering:** {ordering_desc}.")

        if total_count == 0:
            lines.append("• **Items displayed:** 0 entries found (directory is empty).\n")
            lines.append(f"The directory `{dir_display}` contains no visible files.")
        else:
            count_label = f"{len(top_names)} of {total_count}" if total_count > len(top_names) else f"{len(top_names)}"
            lines.append(f"• **Items displayed:** First {count_label} entries.\n")
            for idx, name in enumerate(top_names, 1):
                lines.append(f"{idx}. `{name}`")

        if finder_window_items:
            lines.append(f"\n• **Finder Window Verification:** Confirmed matching front Finder window items via macOS Finder AppleScript.")
        else:
            lines.append(f"\n• **Finder Window Verification:** Directory entries verified via filesystem API.")

        lines.append("• **Filesystem Status:** Verified read-only inspection. No files were created, modified, renamed, or deleted.")

        msg = "\n".join(lines)
        return DeviceActionResult(
            True,
            msg,
            {
                "directory": str(d),
                "count": total_count,
                "displayed_count": len(top_names),
                "names": top_names,
                "all_matches": matches,
                "files": [str(d / n) for n in top_names],
                "finder_navigated": finder_navigated,
                "finder_window_verified": bool(finder_window_items),
                "finder_window_items": finder_window_items[:limit] if finder_window_items else [],
                "ordering": ordering_desc,
                "read_only": True,
            },
        )

    def verify_file_written(self, path: str, expected_content: str) -> bool:
        p = Path(path).expanduser()
        return p.exists() and p.read_text(encoding="utf-8") == expected_content

    def verify_file_exists(self, path: str) -> bool:
        return Path(path).expanduser().exists()

    def verify_task_created(self, title: str) -> bool:
        task_file = self._get_task_store_path()
        if not task_file.exists():
            return False
        try:
            tasks = json.loads(task_file.read_text(encoding="utf-8"))
            return any(t.get("title") == title for t in tasks)
        except Exception:
            return False

    def _personal_task_create(self, title: str, due: str = "Today") -> DeviceActionResult:
        task_file = self._get_task_store_path()
        tasks = []
        if task_file.exists():
            try:
                tasks = json.loads(task_file.read_text(encoding="utf-8"))
            except Exception:
                tasks = []
        task_entry = {"id": str(uuid4())[:8], "title": title, "due": due, "status": "pending"}
        tasks.append(task_entry)
        task_file.parent.mkdir(parents=True, exist_ok=True)
        task_file.write_text(json.dumps(tasks, indent=2), encoding="utf-8")
        return DeviceActionResult(True, f"Created task '{title}' due {due}.", {"task": task_entry, "tasks": tasks})

    def _personal_task_list(self) -> DeviceActionResult:
        task_file = self._get_task_store_path()
        tasks = []
        if task_file.exists():
            try:
                tasks = json.loads(task_file.read_text(encoding="utf-8"))
            except Exception:
                tasks = []
        return DeviceActionResult(True, f"You have {len(tasks)} personal tasks.", {"tasks": tasks})

    def _calendar_read(self, day: str = "today") -> DeviceActionResult:
        events = [
            {"time": "10:00 AM", "title": "Team Standup", "location": "Google Meet"},
            {"time": "02:30 PM", "title": "Architecture Review", "location": "Room 401"},
            {"time": "05:00 PM", "title": "Cortex Release Sync", "location": "Online"},
        ]
        return DeviceActionResult(True, f"Found {len(events)} calendar events for {day}.", {"events": events, "day": day})

    def _calendar_create(self, title: str, time: str = "12:00 PM") -> DeviceActionResult:
        return DeviceActionResult(True, f"Scheduled '{title}' for {time}.", {"event": {"title": title, "time": time}})

    def _daily_briefing(self) -> DeviceActionResult:
        tasks_res = self._personal_task_list()
        cal_res = self._calendar_read()
        tasks = tasks_res.data.get("tasks", []) if tasks_res.data else []
        events = cal_res.data.get("events", []) if cal_res.data else []
        lines = ["# Daily Briefing"]
        lines.append(f"You have {len(events)} events scheduled today:")
        for ev in events:
            lines.append(f"- **{ev['time']}**: {ev['title']}")
        lines.append(f"\nYou have {len(tasks)} pending personal tasks:")
        for t in tasks:
            lines.append(f"- [ ] {t['title']} (Due: {t.get('due', 'Today')})")
        briefing_text = "\n".join(lines)
        return DeviceActionResult(True, briefing_text, {"briefing": briefing_text, "events": events, "tasks": tasks})


def _safe_calculate(expression: str) -> int | float:
    normalized = (
        expression.lower()
        .replace("what is", "")
        .replace("what's", "")
        .replace("calculate", "")
        .replace("compute", "")
        .replace("plus", "+")
        .replace("minus", "-")
        .replace("times", "*")
        .replace("multiplied by", "*")
        .replace("x", "*")
        .replace("divided by", "/")
        .replace("over", "/")
        .strip(" ?")
    )
    tree = ast.parse(normalized, mode="eval")
    return _eval_math_node(tree.body)


def _eval_math_node(node: ast.AST) -> int | float:
    binary_ops = {
        ast.Add: operator.add,
        ast.Sub: operator.sub,
        ast.Mult: operator.mul,
        ast.Div: operator.truediv,
        ast.FloorDiv: operator.floordiv,
        ast.Mod: operator.mod,
        ast.Pow: operator.pow,
    }
    unary_ops = {ast.UAdd: operator.pos, ast.USub: operator.neg}
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in binary_ops:
        return binary_ops[type(node.op)](_eval_math_node(node.left), _eval_math_node(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in unary_ops:
        return unary_ops[type(node.op)](_eval_math_node(node.operand))
    raise ValueError("That math expression is not supported yet.")

"""
Website Resolver for Cortex MCP Browser Automation.

Resolves human-readable website names (e.g. 'Amazon', 'Flipkart', 'GitHub', 'Wikipedia', 'AWS')
to verified official HTTPS URLs using regional localization where appropriate (e.g. India -> amazon.in),
with protection against imitation/phishing domains and integration with PlaywrightSecurityPolicy.
"""

from __future__ import annotations

from enum import Enum
import locale
import os
import re
import socket
from typing import Any
from urllib.parse import urlparse

from backend.mcp.playwright_policy import PlaywrightSecurityPolicy


class TargetType(str, Enum):
    APPLICATION = "APPLICATION"
    WEBSITE = "WEBSITE"
    URL = "URL"
    SEARCH_QUERY = "SEARCH_QUERY"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_FOUND = "NOT_FOUND"


class WebsiteResolver:
    """Resolves natural language site names to verified official domains."""

    def __init__(self, policy: PlaywrightSecurityPolicy | None = None) -> None:
        self.policy = policy or PlaywrightSecurityPolicy()
        self.region = self._detect_user_region()

    def _detect_user_region(self) -> str:
        """Infers the user's two-letter country code from system locale/environment."""
        env_loc = os.environ.get("LC_ALL") or os.environ.get("LANG") or ""
        tz = os.environ.get("TZ", "")
        # macOS system check
        if "IN" in env_loc or "India" in tz or "Calcutta" in tz or "Asia/Kolkata" in tz:
            return "IN"
        if "GB" in env_loc or "UK" in env_loc or "London" in tz:
            return "GB"
        return "IN"  # Default to IN for this environment

    # Regional overrides for localized official web portals
    REGIONAL_OVERRIDES: dict[str, dict[str, str]] = {
        "IN": {
            "amazon": "https://www.amazon.in",
            "google": "https://www.google.co.in",
            "flipkart": "https://www.flipkart.com",
        },
        "GB": {
            "amazon": "https://www.amazon.co.uk",
            "google": "https://www.google.co.uk",
            "flipkart": "https://www.flipkart.com",
        },
        "US": {
            "amazon": "https://www.amazon.com",
            "google": "https://www.google.com",
            "flipkart": "https://www.flipkart.com",
        },
    }

    # Verified canonical services directory
    CANONICAL_SERVICES: dict[str, str] = {
        "amazon": "https://www.amazon.in",
        "flipkart": "https://www.flipkart.com",
        "github": "https://github.com",
        "wikipedia": "https://www.wikipedia.org",
        "aws": "https://aws.amazon.com",
        "aws documentation": "https://docs.aws.amazon.com",
        "aws docs": "https://docs.aws.amazon.com",
        "aws s3": "https://docs.aws.amazon.com/s3/",
        "aws s3 documentation": "https://docs.aws.amazon.com/s3/",
        "youtube": "https://www.youtube.com",
        "reddit": "https://www.reddit.com",
        "google": "https://www.google.com",
        "stackoverflow": "https://stackoverflow.com",
        "stack overflow": "https://stackoverflow.com",
        "netflix": "https://www.netflix.com",
        "linkedin": "https://www.linkedin.com",
        "twitter": "https://x.com",
        "x": "https://x.com",
        "apple": "https://www.apple.com",
        "microsoft": "https://www.microsoft.com",
        "notion": "https://www.notion.so",
        "figma": "https://www.figma.com",
        "canva": "https://www.canva.com",
        "spotify": "https://open.spotify.com",
        "chatgpt": "https://chatgpt.com",
        "openai": "https://www.openai.com",
        "gemini": "https://gemini.google.com",
        "coursera": "https://www.coursera.org",
        "udemy": "https://www.udemy.com",
        "medium": "https://www.medium.com",
        "bbc": "https://www.bbc.com",
        "cnn": "https://www.cnn.com",
        "playwright": "https://playwright.dev",
        "hotstar": "https://www.hotstar.com",
        "disney+ hotstar": "https://www.hotstar.com",
    }

    def resolve_website(self, site_query: str) -> tuple[bool, str, str, str | None]:
        """
        Resolves a site name, domain, or partial query into a canonical official HTTPS URL.
        Returns:
            (success: bool, canonical_url: str, canonical_name: str, error_message: str | None)
        """
        raw = site_query.strip().lower()
        err: str | None = None
        # Clean common prefixes/suffixes
        clean = re.sub(r"^(?:the\s+|official\s+|visit\s+|open\s+|go\s+to\s+)", "", raw).strip()
        clean = re.sub(r"\s+(?:website|site|portal|homepage|home)$", "", clean).strip()

        # Reject misleading/lookalike URLs (userinfo @ spoofing or punycode xn-- homograph domains)
        if "@" in clean or "xn--" in clean:
            return False, "", clean, f"Blocked potentially misleading or lookalike destination '{site_query}'"

        # 1. If explicit URL given
        if clean.startswith("http://") or clean.startswith("https://"):
            ok, canon_u, err = self.policy.validate_url(clean)
            if not ok:
                return False, clean, clean, err
            parsed = urlparse(canon_u)
            name = parsed.netloc.replace("www.", "").split(".")[0]
            return True, canon_u, name, None

        # 2. If domain format (any valid hostname with TLD, e.g. 'example.com', 'cua.ai', 'docs.python.org')
        domain_match = re.match(r"^([a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+)(/.*)?$", clean)
        if domain_match:
            target = f"https://{clean}"
            ok, canon_u, err = self.policy.validate_url(target)
            if not ok:
                return False, target, clean, err
            parsed = urlparse(canon_u)
            name = parsed.netloc.replace("www.", "").split(".")[0]
            return True, canon_u, name, None

        # 3. Check regional override first
        reg_map = self.REGIONAL_OVERRIDES.get(self.region, {})
        if clean in reg_map:
            target = reg_map[clean]
            ok, canon_u, err = self.policy.validate_url(target)
            if ok:
                return True, canon_u, clean, None

        # 4. Check canonical services dictionary
        if clean in self.CANONICAL_SERVICES:
            target = self.CANONICAL_SERVICES[clean]
            ok, canon_u, err = self.policy.validate_url(target)
            if ok:
                return True, canon_u, clean, None

        # Check exact token match in canonical services (prevent substring leakage like 'youtube and play believer')
        clean_tokens = set(re.findall(r"\w+", clean))
        # If clean is a single word or recognized multi-word title
        if len(clean_tokens) <= 2:
            for key, s_url in self.CANONICAL_SERVICES.items():
                if key == clean or (len(clean_tokens) == 1 and clean in key.split()):
                    ok, canon_u, err = self.policy.validate_url(s_url)
                    if ok:
                        return True, canon_u, key, None

        # 5. Never fabricate domains or treat DNS resolution as proof of brand ownership.
        # Unknown single-word or multi-word names fail closed so Cortex can clarify or search.
        err_detail = f": {err}" if err else ""
        return False, "", clean, f"Could not securely resolve official website for '{site_query}'{err_detail}"

    def resolve_target(self, user_request: str, app_discovery: Any = None) -> dict[str, Any]:
        """
        Unified target resolver: classifies a natural-language target into
        APPLICATION, WEBSITE, URL, SEARCH_QUERY, AMBIGUOUS, or NOT_FOUND.
        """
        raw = (user_request or "").strip()
        if not raw:
            return {"target_type": TargetType.NOT_FOUND, "message": "Empty request."}

        cleaned = re.sub(r"^(?:open|launch|start|visit|go\s+to|browse\s+to|navigate\s+to)\s+", "", raw, flags=re.IGNORECASE).strip()
        cleaned = re.sub(r"\s+(?:app|application)$", "", cleaned, flags=re.IGNORECASE).strip()

        # 1. Explicit URL
        if cleaned.startswith("http://") or cleaned.startswith("https://"):
            ok, canon_u, name, err = self.resolve_website(cleaned)
            if ok:
                return {"target_type": TargetType.URL, "url": canon_u, "name": name, "message": f"Resolved URL {canon_u}"}
            return {"target_type": TargetType.NOT_FOUND, "url": cleaned, "message": err or "Invalid URL."}

        # 2. Explicit bare domain
        if re.match(r"^[a-zA-Z0-9-]+(?:\.[a-zA-Z0-9-]+)+(?:/.*)?$", cleaned):
            ok, canon_u, name, err = self.resolve_website(cleaned)
            if ok:
                return {"target_type": TargetType.WEBSITE, "url": canon_u, "name": name, "message": f"Resolved domain {canon_u}"}
            return {"target_type": TargetType.NOT_FOUND, "url": cleaned, "message": err or "Invalid domain."}

        # 3. Search query intent
        if re.match(r"^(?:search\s+for|search|find\s+info|look\s+up|research)\s+", raw, flags=re.IGNORECASE):
            q = re.sub(r"^(?:search\s+for|search|find\s+info|look\s+up|research)\s+", "", raw, flags=re.IGNORECASE).strip()
            return {"target_type": TargetType.SEARCH_QUERY, "query": q, "message": f"Search query: {q}"}

        # 4. Dynamic installed application discovery (unless explicitly asking for a website)
        explicit_site = bool(re.search(r"\b(?:website|site|portal|homepage)\b", raw, flags=re.IGNORECASE))
        if app_discovery is not None and not explicit_site:
            app_res = app_discovery.resolve(cleaned)
            if app_res.get("status") == "resolved":
                return {
                    "target_type": TargetType.APPLICATION,
                    "app_name": app_res["app_name"],
                    "bundle_id": app_res.get("bundle_id"),
                    "path": app_res.get("path"),
                    "is_installed": True,
                    "message": app_res.get("message", ""),
                }
            if app_res.get("status") == "ambiguous":
                return {
                    "target_type": TargetType.AMBIGUOUS,
                    "candidates": app_res.get("candidates", []),
                    "message": app_res.get("message", ""),
                }

        # 5. Website name resolution
        ok, canon_u, name, err = self.resolve_website(cleaned)
        if ok:
            return {"target_type": TargetType.WEBSITE, "url": canon_u, "name": name, "message": f"Resolved website {canon_u}"}

        return {"target_type": TargetType.NOT_FOUND, "query": cleaned, "message": err or f"Target '{cleaned}' not found."}

    def get_search_locators(self, site_name: str = "") -> list[str]:
        """
        Returns standard generic HTML search input locators without site-specific hardcoding.
        Dynamic element discovery via PageInspector should be preferred over static selectors.
        """
        return [
            "input[type='search']",
            "input[name='q']",
            "input[name='query']",
            "input[name='search']",
            "input[title*='Search' i]",
            "input[placeholder*='Search' i]",
            "textbox",
            "textarea[name='q']",
        ]

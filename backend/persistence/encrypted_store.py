from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from cryptography.fernet import Fernet


class EncryptedMemoryStore:
    def __init__(self, db_path: str = "cortex-memory.sqlite3", key: bytes | None = None) -> None:
        self.db_path = Path(db_path)
        if not key:
            env_key = os.getenv("CORTEX_MEMORY_KEY") or os.getenv("CORTEX_ENCRYPTION_KEY")
            if env_key:
                key = env_key.strip().encode()
            else:
                key_file = self.db_path.parent / ".memory_key"
                if key_file.exists():
                    try:
                        key = key_file.read_bytes().strip()
                    except Exception:
                        pass
                if not key:
                    key = Fernet.generate_key()
                    try:
                        self.db_path.parent.mkdir(parents=True, exist_ok=True)
                        key_file.write_bytes(key)
                    except Exception:
                        pass
        self.key = key
        self.fernet = Fernet(self.key)
        self._init_db()

    def _init_db(self) -> None:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.db_path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS memories (
                    id TEXT PRIMARY KEY,
                    kind TEXT NOT NULL,
                    ciphertext BLOB NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_memories_kind ON memories(kind)"
            )

    def put(self, memory_id: str, kind: str, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload, sort_keys=True, default=str).encode()
        ciphertext = self.fernet.encrypt(raw)
        try:
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO memories (id, kind, ciphertext) VALUES (?, ?, ?)",
                    (memory_id, kind, ciphertext),
                )
        except sqlite3.OperationalError:
            self._init_db()
            with sqlite3.connect(self.db_path) as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO memories (id, kind, ciphertext) VALUES (?, ?, ?)",
                    (memory_id, kind, ciphertext),
                )

    def get(self, memory_id: str) -> dict[str, Any] | None:
        try:
            with sqlite3.connect(self.db_path) as conn:
                row = conn.execute("SELECT ciphertext FROM memories WHERE id = ?", (memory_id,)).fetchone()
        except sqlite3.OperationalError:
            self._init_db()
            with sqlite3.connect(self.db_path) as conn:
                row = conn.execute("SELECT ciphertext FROM memories WHERE id = ?", (memory_id,)).fetchone()
        if not row:
            return None
        try:
            return json.loads(self.fernet.decrypt(row[0]).decode())
        except Exception:
            return None

    def update(self, memory_id: str, payload: dict[str, Any]) -> bool:
        """Update payload of an existing memory."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                row = conn.execute("SELECT kind FROM memories WHERE id = ?", (memory_id,)).fetchone()
                if not row:
                    return False
                raw = json.dumps(payload, sort_keys=True).encode()
                ciphertext = self.fernet.encrypt(raw)
                conn.execute(
                    "UPDATE memories SET ciphertext = ? WHERE id = ?",
                    (ciphertext, memory_id),
                )
                return True
        except sqlite3.OperationalError:
            self._init_db()
            return False

    def delete(self, memory_id: str) -> bool:
        """Delete an individual memory by id."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                cur = conn.execute("DELETE FROM memories WHERE id = ?", (memory_id,))
                return cur.rowcount > 0
        except sqlite3.OperationalError:
            self._init_db()
            return False

    def clear(self, kind: str | None = None) -> int:
        """Clear memories, optionally filtered by kind."""
        try:
            with sqlite3.connect(self.db_path) as conn:
                if kind:
                    cur = conn.execute("DELETE FROM memories WHERE kind = ?", (kind,))
                else:
                    cur = conn.execute("DELETE FROM memories")
                return cur.rowcount
        except sqlite3.OperationalError:
            self._init_db()
            return 0

    def list(self, kind: str | None = None) -> list[dict[str, Any]]:
        query = "SELECT id, kind, ciphertext, created_at FROM memories"
        params: tuple[str, ...] = ()
        if kind:
            query += " WHERE kind = ?"
            params = (kind,)
        query += " ORDER BY created_at DESC"
        try:
            with sqlite3.connect(self.db_path) as conn:
                rows = conn.execute(query, params).fetchall()
        except sqlite3.OperationalError:
            self._init_db()
            with sqlite3.connect(self.db_path) as conn:
                rows = conn.execute(query, params).fetchall()
        items = []
        for row in rows:
            try:
                decrypted = json.loads(self.fernet.decrypt(row[2]).decode())
                items.append({
                    "id": row[0],
                    "kind": row[1],
                    "payload": decrypted,
                    "createdAt": row[3],
                })
            except Exception:
                continue
        return items

    def search_relevant(
        self,
        query: str,
        kinds: list[str] | tuple[str, ...] | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Relevance-based search over encrypted durable memories.
        
        Filters by kind at the SQL level BEFORE decryption to avoid decrypting
        unrelated records (e.g. thousands of task records).
        Decodes payloads and computes lexical relevance scoring against query tokens.
        """
        if kinds is None:
            kinds = ["fact", "preference", "project"]
        
        target_kinds = [k for k in kinds if k not in ("task", "audit_log", "history")]
        if not target_kinds:
            return []

        clean_query = (query or "").strip().lower()
        stopwords = {
            "a", "about", "an", "and", "are", "as", "at", "be", "by", "can",
            "cortex", "did", "do", "does", "for", "from", "had", "has", "have",
            "he", "her", "him", "his", "how", "i", "if", "in", "is", "it", "its",
            "me", "my", "myself", "no", "not", "of", "on", "or", "our", "ours",
            "please", "she", "so", "tell", "that", "the", "their", "them", "then",
            "there", "these", "they", "this", "to", "us", "was", "we", "were",
            "what", "whatever", "when", "where", "which", "who", "whom", "whose",
            "why", "will", "with", "would", "you", "your", "yours"
        }
        raw_tokens = [w for w in re.findall(r"\b[a-zA-Z0-9_\-\.]{2,}\b", clean_query)]
        content_tokens = [t for t in raw_tokens if t not in stopwords]

        # If query has no substantive keywords, check if it's an explicit preference or memory inquiry
        is_pref_query = any(w in clean_query for w in ("preference", "prefer", "favorite", "like", "settings"))
        is_memory_inquiry = any(w in clean_query for w in ("remember", "memory", "recall", "know about me", "my profile"))

        placeholders = ",".join("?" for _ in target_kinds)
        sql = f"SELECT id, kind, ciphertext, created_at FROM memories WHERE kind IN ({placeholders})"
        try:
            with sqlite3.connect(self.db_path) as conn:
                rows = conn.execute(sql, tuple(target_kinds)).fetchall()
        except sqlite3.OperationalError:
            self._init_db()
            with sqlite3.connect(self.db_path) as conn:
                rows = conn.execute(sql, tuple(target_kinds)).fetchall()

        if not rows:
            return []

        candidates = []
        for row in rows:
            mem_id, kind, ciphertext, created_at = row
            try:
                decrypted = json.loads(self.fernet.decrypt(ciphertext).decode())
            except Exception:
                continue

            # Extract searchable text tokens from decrypted payload
            def _extract_strings(obj: Any) -> list[str]:
                res = []
                if isinstance(obj, str):
                    res.append(obj)
                elif isinstance(obj, dict):
                    for k, v in obj.items():
                        res.append(str(k))
                        res.extend(_extract_strings(v))
                elif isinstance(obj, (list, tuple, set)):
                    for it in obj:
                        res.extend(_extract_strings(it))
                return res

            extracted_strings = _extract_strings(decrypted)
            combined_text = " ".join([mem_id, kind] + extracted_strings).lower()
            payload_tokens = set(re.findall(r"\b[a-zA-Z0-9_\-\.]{2,}\b", combined_text))

            score = 0
            if content_tokens:
                # Token matching and exact substring matching
                for token in content_tokens:
                    if token in payload_tokens:
                        score += 3
                    elif any(token in p for p in payload_tokens):
                        score += 1
                for phrase in [clean_query]:
                    for s in extracted_strings:
                        s_low = s.lower()
                        if len(phrase) >= 4 and phrase in s_low:
                            score += 5
                        elif len(s_low) >= 4 and s_low in phrase:
                            score += 5
            elif is_pref_query and kind == "preference":
                score = 2
            elif is_memory_inquiry:
                score = 1

            if score > 0:
                candidates.append({
                    "id": mem_id,
                    "kind": kind,
                    "payload": decrypted,
                    "createdAt": created_at,
                    "score": score,
                })

        candidates.sort(key=lambda x: (x["score"], x.get("createdAt", "")), reverse=True)
        return candidates[:limit]

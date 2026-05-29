"""Group parsed messages into searchable exchange-based chunks."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Sequence

from .config import (
    CHUNK_OVERLAP_CHARS,
    MAX_CHUNK_CHARS,
    MIN_EXCHANGE_CHARS,
    TARGET_CHUNK_CHARS,
)
from .parser import Message


@dataclass
class Chunk:
    index: int
    content: str
    preview: str
    content_hash: str
    message_type: str  # "exchange", "user", "assistant"
    tool_names: list[str] = field(default_factory=list)
    model: str = ""
    git_branch: str = ""
    timestamp_start: str = ""
    timestamp_end: str = ""
    meta: dict = field(default_factory=dict)


@dataclass
class Exchange:
    """A user message paired with its assistant responses."""

    user: Message | None
    assistants: list[Message] = field(default_factory=list)
    extra_messages: list[Message] = field(default_factory=list)

    def ordered_messages(self) -> list[Message]:
        messages = []
        if self.user:
            messages.append(self.user)
        messages.extend(self.assistants)
        messages.extend(self.extra_messages)
        return messages

    @property
    def text(self) -> str:
        parts = []
        for msg in self.ordered_messages():
            if msg.text:
                parts.append(f"[{msg.type}] {msg.text}")
        all_tools = self.tool_names
        if all_tools:
            parts.append(f"[tools: {', '.join(all_tools)}]")
        return "\n\n".join(parts)

    @property
    def tool_names(self) -> list[str]:
        seen = set()
        tools = []
        for msg in self.ordered_messages():
            for t in msg.tool_names:
                if t not in seen:
                    seen.add(t)
                    tools.append(t)
        return tools

    @property
    def timestamp_start(self) -> str:
        for msg in self.ordered_messages():
            if msg.timestamp:
                return msg.timestamp
        return ""

    @property
    def timestamp_end(self) -> str:
        for msg in reversed(self.ordered_messages()):
            if msg.timestamp:
                return msg.timestamp
        return ""

    @property
    def model(self) -> str:
        for msg in self.ordered_messages():
            if msg.model:
                return msg.model
        return ""

    @property
    def git_branch(self) -> str:
        for msg in self.ordered_messages():
            if msg.git_branch:
                return msg.git_branch
        return ""


def group_exchanges(messages: Sequence[Message]) -> list[Exchange]:
    """Group sequential messages into exchanges (user + assistant responses)."""
    exchanges: list[Exchange] = []
    current: Exchange | None = None

    for msg in messages:
        if msg.type == "user":
            if current is not None:
                exchanges.append(current)
            current = Exchange(user=msg)
        elif msg.type == "assistant":
            if current is None:
                # Assistant message without a preceding user message
                current = Exchange(user=None)
            current.assistants.append(msg)

    if current is not None:
        exchanges.append(current)

    return exchanges


def _hard_split(text: str, max_chars: int) -> list[str]:
    """Hard split at newline boundaries when paragraph splitting isn't enough."""
    lines = text.split("\n")
    chunks = []
    current = ""
    for line in lines:
        candidate = current + "\n" + line if current else line
        if len(candidate) > max_chars and current:
            chunks.append(current)
            current = line
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks if chunks else [text[:max_chars]]


def _split_long_text(text: str, user_prefix: str) -> list[str]:
    """Split text that exceeds MAX_CHUNK_CHARS into smaller pieces.

    Splits at paragraph boundaries (\n\n), then falls back to line boundaries.
    Keeps user_prefix on each sub-chunk.
    """
    if len(text) <= MAX_CHUNK_CHARS:
        return [text]

    # The assistant part is everything after the user prefix
    if user_prefix and text.startswith(user_prefix):
        body = text[len(user_prefix):]
    else:
        user_prefix = ""
        body = text

    paragraphs = body.split("\n\n")
    chunks = []
    current_chunk = user_prefix

    for para in paragraphs:
        candidate = current_chunk + "\n\n" + para if current_chunk != user_prefix else user_prefix + para
        if len(candidate) > TARGET_CHUNK_CHARS and current_chunk != user_prefix:
            chunks.append(current_chunk.strip())
            current_chunk = user_prefix + "\n\n" + para
        else:
            current_chunk = candidate

    if current_chunk.strip() and current_chunk.strip() != user_prefix.strip():
        chunks.append(current_chunk.strip())

    if not chunks:
        chunks = [text]

    # Second pass: hard-split any chunk still over MAX_CHUNK_CHARS at line boundaries
    final = []
    for chunk in chunks:
        if len(chunk) > MAX_CHUNK_CHARS:
            final.extend(_hard_split(chunk, TARGET_CHUNK_CHARS))
        else:
            final.append(chunk)

    return final


def _content_hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()


def chunk_exchanges(exchanges: list[Exchange]) -> list[Chunk]:
    """Convert exchanges into indexed, searchable chunks.

    - Merges short exchanges (< MIN_EXCHANGE_CHARS) with the next one
    - Splits long exchanges (> MAX_CHUNK_CHARS) at paragraph boundaries
    """
    # First pass: merge short exchanges
    merged: list[Exchange] = []
    pending: Exchange | None = None

    for ex in exchanges:
        text = ex.text
        if pending is not None:
            # Merge: combine pending with current
            merged_user = pending.user or ex.user
            extra_user = [] if pending.user is None else ([ex.user] if ex.user else [])
            pending = Exchange(
                user=merged_user,
                assistants=pending.assistants,
                extra_messages=pending.extra_messages + extra_user + ex.assistants,
            )
            combined_text = pending.text
            if len(combined_text) >= MIN_EXCHANGE_CHARS:
                merged.append(pending)
                pending = None
            # If still short, keep merging
            continue

        if len(text) < MIN_EXCHANGE_CHARS:
            pending = ex
        else:
            merged.append(ex)

    if pending is not None:
        merged.append(pending)

    # Second pass: split long exchanges and produce chunks
    chunks: list[Chunk] = []
    chunk_idx = 0

    for ex in merged:
        text = ex.text
        user_prefix = f"[user] {ex.user.text[:200]}" if ex.user else ""

        if len(text) > MAX_CHUNK_CHARS:
            sub_texts = _split_long_text(text, user_prefix)
        else:
            sub_texts = [text]

        for sub_text in sub_texts:
            chunks.append(Chunk(
                index=chunk_idx,
                content=sub_text,
                preview=sub_text[:200],
                content_hash=_content_hash(sub_text),
                message_type="exchange",
                tool_names=ex.tool_names,
                model=ex.model,
                git_branch=ex.git_branch,
                timestamp_start=ex.timestamp_start,
                timestamp_end=ex.timestamp_end,
                meta={
                    "cwd": (ex.user.cwd if ex.user else ""),
                    "tools": ex.tool_names,
                },
            ))
            chunk_idx += 1

    return chunks

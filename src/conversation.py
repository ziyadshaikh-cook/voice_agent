"""Conversation state and turn orchestration for the web UI.

src/agent.py already has this loop for the terminal version, but it talks
in one-shot questions (record -> answer -> forget). This module does the
same four steps (ask the model, maybe run a tool, maybe ask again with the
tool's result, return the answer) but keeps a running history so the chat
in the browser behaves like an actual conversation, and it persists that
history to disk so a server restart doesn't wipe the chat.
"""
import json
import time
import uuid
from pathlib import Path

from src.reasoning import chat_completion, parse_tool_call
from src.tools import TOOLS

# How many past messages (user + assistant, combined) to send back to the
# model as context. Bounds the prompt size so a long-running chat doesn't
# keep growing the request forever. 24 messages is ~12 exchanges.
MAX_HISTORY_MESSAGES = 24

HISTORY_PATH = Path("tmp") / "conversation_history.json"

# Uploaded-file text waiting to be attached to the next message the person
# sends. Populated by the /api/upload route in server.py, consumed here.
# In-memory only and keyed by a random id: losing pending (not-yet-sent)
# attachments on a server restart is an acceptable gap for a single-user
# local tool, not something worth persisting.
_pending_attachments = {}


def store_attachment(filename, text, truncated):
    attachment_id = uuid.uuid4().hex[:12]
    _pending_attachments[attachment_id] = {
        "filename": filename,
        "text": text,
        "truncated": truncated,
    }
    return attachment_id


class ConversationManager:
    def __init__(self, history_path=HISTORY_PATH):
        self.history_path = history_path
        self.messages = self._load()

    def _load(self):
        if self.history_path.exists():
            try:
                return json.loads(self.history_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                # A corrupted history file shouldn't stop the server from
                # starting, it just means we start a fresh conversation.
                return []
        return []

    def _save(self):
        self.history_path.parent.mkdir(parents=True, exist_ok=True)
        self.history_path.write_text(
            json.dumps(self.messages, indent=2), encoding="utf-8"
        )

    def reset(self):
        self.messages = []
        self._save()

    def _model_context(self):
        """The plain {role, content} pairs the model sees, oldest first,
        capped to MAX_HISTORY_MESSAGES so the prompt stays bounded.
        """
        trimmed = self.messages[-MAX_HISTORY_MESSAGES:]
        return [{"role": m["role"], "content": m["content"]} for m in trimmed]

    def handle_turn(self, typed_text, attachment_ids=None):
        """Runs one full turn: adds the user's message (with any attached
        file text folded in), asks the model, runs a tool if the model
        asked for one, and returns the assistant's reply as a dict ready
        to send to the frontend. Also appends both messages to history
        and persists it.
        """
        attachment_ids = attachment_ids or []
        attachments = []
        for attachment_id in attachment_ids:
            attachment = _pending_attachments.pop(attachment_id, None)
            if attachment:
                attachments.append(attachment)

        model_content = _build_model_content(typed_text, attachments)
        display_text = typed_text.strip()

        user_message = {
            "role": "user",
            "content": model_content,
            "display_text": display_text,
            "attachments": [a["filename"] for a in attachments],
            "timestamp": time.time(),
        }
        self.messages.append(user_message)

        reply = self._ask_and_maybe_use_tool()

        assistant_message = {
            "role": "assistant",
            "content": reply["text"],
            "display_text": reply["text"],
            "attachments": [],
            "tool": reply["tool"],
            "timestamp": time.time(),
        }
        self.messages.append(assistant_message)
        self._save()

        return assistant_message

    def _ask_and_maybe_use_tool(self):
        """Returns {"text": final_reply, "tool": tool_info_or_None}."""
        raw_reply = chat_completion(self._model_context())
        tool_name, argument = parse_tool_call(raw_reply)

        if not tool_name or tool_name not in TOOLS:
            return {"text": raw_reply, "tool": None}

        try:
            tool_result = TOOLS[tool_name](argument)
        except ValueError:
            return {
                "text": "I couldn't work that out. Could you rephrase the question?",
                "tool": {"name": tool_name, "argument": argument, "result": None},
            }

        # Ask again with the tool's result folded in, without permanently
        # storing this intermediate exchange in history, same spirit as
        # src/agent.py's follow_up step, just scoped to this one call.
        follow_up_context = self._model_context() + [
            {"role": "assistant", "content": raw_reply},
            {
                "role": "user",
                "content": (
                    f"The {tool_name} tool returned: {tool_result}. "
                    "Give a short, direct answer using this result. "
                    "Do not mention tools or JSON."
                ),
            },
        ]
        final_text = chat_completion(follow_up_context)
        return {
            "text": final_text,
            "tool": {"name": tool_name, "argument": argument, "result": tool_result},
        }


def _build_model_content(typed_text, attachments):
    if not attachments:
        return typed_text.strip()

    parts = []
    for attachment in attachments:
        note = " (truncated, file is longer)" if attachment["truncated"] else ""
        parts.append(
            f"--- Attached file: {attachment['filename']}{note} ---\n"
            f"{attachment['text']}\n--- end of file ---"
        )

    instruction = typed_text.strip() or "Please summarize this file."
    return "\n\n".join(parts) + f"\n\n{instruction}"

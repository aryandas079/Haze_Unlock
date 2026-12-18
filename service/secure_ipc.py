"""Named-pipe protocol v2 between the credential provider and the face service.

Transport security (Windows):
  * the pipe DACL admits only SYSTEM and the service account, and remote clients are
    rejected (PIPE_REJECT_REMOTE_CLIENTS);
  * the service impersonates each client and serves sign-in commands to SYSTEM only;
  * the provider checks the server process's token user before trusting a reply
    (see credential_provider/FaceCredential.cpp, VerifyPipeServer).

Message format: one UTF-8 JSON object per pipe message, at most MAX_MESSAGE bytes.
Requests:   {"v":2,"type":"verify","nonce":"<32-64 hex>","sid":"S-1-...","scenario":"unlock"}
Progress:   {"v":2,"type":"progress","nonce":...,"state":...,"status":...,"prompt":...}
Final:      {"v":2,"type":"result","nonce":...,"sid":...,"session":...,"issued_tick":...,"ttl_ms":...,
             "status":"verified|failed|no_face|locked_out|error|wrong_user", ...}

Anything malformed is answered with {"type":"result","status":"error","reason":"bad_request"}.
"""
from __future__ import annotations

import json

from service.authentication_session import valid_nonce, valid_sid

PROTOCOL_VERSION = 2
MAX_MESSAGE = 4096
SCENARIOS = {"unlock", "logon", "credui"}
LEGACY_COMMANDS = {"PING", "STATUS", "DIAGNOSTICS", "VERIFY", "VERIFY_LOCKSCREEN", "GET_TIMEOUT", "STOP", "EXIT",
                   "RESTART"}


class ProtocolError(ValueError):
    pass


def encode(message: dict) -> bytes:
    data = json.dumps(message, separators=(",", ":"), ensure_ascii=True).encode("ascii")
    if len(data) > MAX_MESSAGE:
        raise ProtocolError("message too large")
    return data


def parse_request(raw: bytes) -> dict:
    """Validate a client request. Returns {"kind": "v2"|"legacy", ...}."""
    if not raw or len(raw) > MAX_MESSAGE:
        raise ProtocolError("bad_length")
    try:
        text = raw.decode("utf-8").strip()
    except UnicodeDecodeError as exc:
        raise ProtocolError("bad_encoding") from exc
    if not text.startswith("{"):
        command = text.split(None, 1)[0] if text else ""
        if command.startswith("SET_TIMEOUT"):
            return {"kind": "legacy", "command": "SET_TIMEOUT", "argument": text[len("SET_TIMEOUT"):].strip()}
        if command not in LEGACY_COMMANDS or (command != text and command != "SET_TIMEOUT"):
            raise ProtocolError("unknown_command")
        return {"kind": "legacy", "command": command}
    try:
        message = json.loads(text)
    except ValueError as exc:
        raise ProtocolError("bad_json") from exc
    if not isinstance(message, dict) or message.get("v") != PROTOCOL_VERSION:
        raise ProtocolError("bad_version")
    kind = message.get("type")
    if kind == "verify":
        if not valid_nonce(message.get("nonce")):
            raise ProtocolError("bad_nonce")
        if not valid_sid(message.get("sid")):
            raise ProtocolError("bad_sid")
        scenario = message.get("scenario", "unlock")
        if scenario not in SCENARIOS:
            raise ProtocolError("bad_scenario")
        return {"kind": "v2", "type": "verify", "nonce": message["nonce"], "sid": message["sid"], "scenario": scenario}
    if kind in ("status", "diagnostics", "ping"):
        return {"kind": "v2", "type": kind}
    raise ProtocolError("unknown_type")


def progress(nonce: str, state: str, status: str, prompt: str | None = None, **extra) -> dict:
    message = {"v": PROTOCOL_VERSION, "type": "progress", "nonce": nonce, "state": state, "status": status}
    if prompt:
        message["prompt"] = prompt
    message.update(extra)
    return message


def error_result(reason: str, nonce: str | None = None) -> dict:
    message = {"v": PROTOCOL_VERSION, "type": "result", "status": "error", "reason": reason}
    if nonce:
        message["nonce"] = nonce
    return message


def validate_result(reply: dict, nonce: str, sid: str, now_tick: int) -> bool:
    """Reference implementation of the provider-side checks (mirrored in C++)."""
    if not isinstance(reply, dict) or reply.get("v") != PROTOCOL_VERSION or reply.get("type") != "result":
        return False
    if reply.get("status") != "verified" or reply.get("nonce") != nonce or reply.get("sid") != sid:
        return False
    issued, ttl = reply.get("issued_tick"), reply.get("ttl_ms")
    if not isinstance(issued, int) or not isinstance(ttl, int) or not 0 < ttl <= 3000:
        return False
    return 0 <= now_tick - issued <= ttl

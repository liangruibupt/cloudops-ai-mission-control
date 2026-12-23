import json
import logging
import re
import traceback
from collections.abc import Mapping

_sensitive_key = re.compile(
    r"password|secret|token|api[_-]?key|account[_-]?key|authorization|credential|"
    r"connection[_-]?string|settings",
    re.IGNORECASE,
)
_assignment = re.compile(
    r"(?i)\b([\w-]*(?:password|secret|token|api[_-]?key|account[_-]?key|"
    r"""authorization|credential|connection[_-]?string))['"]?\s*[:=]\s*"""
    r"""("(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s,;]+)"""
)
_bearer = re.compile(r"(?i)\b(?:bearer|basic)\s+[a-z0-9._~+/-]+=*")
_jwt = re.compile(r"\beyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\b")
_connection = re.compile(r"(?i)\b(?:postgres(?:ql)?|mysql|redis|amqp)://[^\s\"']+")


def redact(value):
    if isinstance(value, Mapping):
        return {
            key: "[REDACTED]" if _sensitive_key.search(str(key)) else redact(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact(item) for item in value]
    if isinstance(value, tuple):
        return tuple(redact(item) for item in value)
    if isinstance(value, str):
        value = _connection.sub("[REDACTED]", value)
        value = _bearer.sub("******", value)
        value = _jwt.sub("[REDACTED]", value)
        return _assignment.sub(r"\1=[REDACTED]", value)
    return value


def install_log_redaction():
    factory = logging.getLogRecordFactory()
    if getattr(factory, "_redacts_secrets", False):
        return

    def safe_record(*args, **kwargs):
        record = factory(*args, **kwargs)
        if isinstance(record.msg, Mapping):
            record.msg = redact(record.msg)
        if isinstance(record.args, (tuple, Mapping)):
            record.args = redact(record.args)
        record.msg = redact(record.getMessage())
        record.args = ()
        if record.exc_info:
            record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)))
            record.exc_info = None
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return record

    safe_record._redacts_secrets = True
    logging.setLogRecordFactory(safe_record)


class RedactResponses:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        start = None
        body = bytearray()
        json_response = False

        async def send_safe(message):
            nonlocal start, json_response
            if message["type"] == "http.response.start":
                headers = dict(message["headers"])
                json_response = b"application/json" in headers.get(b"content-type", b"").lower()
                json_response = json_response and b"content-encoding" not in headers
                if json_response:
                    start = message
                    return
            if message["type"] == "http.response.body" and json_response:
                body.extend(message.get("body", b""))
                if message.get("more_body", False):
                    return
                try:
                    content = json.dumps(redact(json.loads(body)), ensure_ascii=False).encode()
                except (ValueError, UnicodeError):
                    content = b'{"detail":"Unable to safely render response"}'
                headers = [(key, value) for key, value in start["headers"]
                           if key.lower() != b"content-length"]
                headers.append((b"content-length", str(len(content)).encode()))
                await send({**start, "headers": headers})
                await send({"type": "http.response.body", "body": content})
                return
            await send(message)

        await self.app(scope, receive, send_safe)

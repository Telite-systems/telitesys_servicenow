"""Structured logs: one JSON object per line, with the request id and no personal data."""

import json
import logging
import sys

from .context import actor_or_none

STANDARD = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "taskName"}


class JsonFormatter(logging.Formatter):
    def format(self, record):
        who = actor_or_none()
        entry = {"time": self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z"), "level": record.levelname, "logger": record.name,
                 "message": record.getMessage()}
        if who is not None:
            entry.update(request_id=who.request_id, member=who.membership_id)
        entry.update({k: v for k, v in record.__dict__.items() if k not in STANDARD and isinstance(v, (str, int, float, bool, type(None)))})
        if record.exc_info:
            entry["trace"] = self.formatException(record.exc_info)
        return json.dumps(entry, ensure_ascii=False)


def configure_logging(app):
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger("telite")
    root.handlers, root.propagate = [handler], app.config["APP_ENV"] == "test"
    root.setLevel(logging.WARNING if app.config["APP_ENV"] == "test" else logging.INFO)
    logging.getLogger("fontTools").setLevel(logging.ERROR)

import io
import json
import urllib.error

import pytest

from pdfctx import reading


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def _err(code, retry_after=None):
    headers = {"retry-after": retry_after} if retry_after is not None else {}
    return urllib.error.HTTPError("https://x", code, "err", headers, io.BytesIO(b""))


def test_retries_429_then_succeeds(monkeypatch):
    calls, waits = [], []
    outcomes = [_err(429, "3"), _err(503), _Resp(json.dumps({"ok": 1}).encode())]

    def fake(req, timeout):
        calls.append(req)
        out = outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out

    monkeypatch.setattr(reading.urllib.request, "urlopen", fake)
    assert reading._post("https://x", {}, {"a": 1}, sleep=waits.append) == {"ok": 1}
    assert len(calls) == 3
    assert waits == [3.0, 4.0]


def test_does_not_retry_client_errors(monkeypatch):
    def fake(req, timeout):
        raise _err(400)

    monkeypatch.setattr(reading.urllib.request, "urlopen", fake)
    with pytest.raises(reading.PdfctxError):
        reading._post("https://x", {}, {}, sleep=lambda s: None)


def test_gives_up_after_max_attempts(monkeypatch):
    n = []

    def fake(req, timeout):
        n.append(1)
        raise _err(429)

    monkeypatch.setattr(reading.urllib.request, "urlopen", fake)
    with pytest.raises(reading.PdfctxError):
        reading._post("https://x", {}, {}, sleep=lambda s: None)
    assert len(n) == reading.MAX_ATTEMPTS


def test_does_not_retry_when_out_of_credit(monkeypatch):
    n = []
    body = b'{"error": {"type": "insufficient_quota", "code": "credit_balance_exhausted"}}'

    def fake(req, timeout):
        n.append(1)
        raise urllib.error.HTTPError("https://x", 429, "err", {}, io.BytesIO(body))

    monkeypatch.setattr(reading.urllib.request, "urlopen", fake)
    with pytest.raises(reading.PdfctxError, match="credit_balance_exhausted"):
        reading._post("https://x", {}, {}, sleep=lambda s: None)
    assert len(n) == 1

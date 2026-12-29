"""Read a single local HTML table for a synthetic daily CSV snapshot."""

from html.parser import HTMLParser
from http.client import HTTPConnection, HTTPResponse
import json
from pathlib import Path
import re
import runpy
import signal
import sys


_MAX_BYTES = 2 * 1024 * 1024
_TIMEOUT = 5


class _Table(HTMLParser):
    """Require one explicit thead row and one nonempty tbody with plain cells."""

    def __init__(self, table_id: str):
        super().__init__()
        self.table_id = table_id
        self.records: list[list[str]] = []
        self.depth = 0
        self.expected: tuple[str, ...] = ()
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            ids = [value for name, value in attrs if name == "id"]
            if self.expected:
                raise ValueError("nested table")
            if self.table_id in ids:
                if self.depth or self.records or len(ids) != 1:
                    raise ValueError("ambiguous table")
                self.expected = ("thead",)
            self.depth += 1
        elif self.expected:
            if tag not in self.expected or {"rowspan", "colspan"} & dict(attrs).keys():
                raise ValueError("invalid table structure")
            if tag in ("thead", "tbody"):
                self.expected = ("tr",)
            elif tag == "tr":
                self.expected = ("td",) if self.records else ("th",)
                self.records.append([])
            else:
                self.text.clear()
                self.expected = ("/" + tag,)

    def handle_data(self, data):
        if self.expected in (("/th",), ("/td",)):
            self.text.append(data)
        elif self.expected and data.strip():
            raise ValueError("unexpected table text")

    def handle_endtag(self, tag):
        if tag == "table":
            if not self.depth:
                raise ValueError("unexpected table end")
            self.depth -= 1
        if not self.expected:
            return
        if "/" + tag not in self.expected:
            raise ValueError("invalid table end")
        if tag in ("th", "td"):
            self.records[-1].append("".join(self.text).strip())
            self.expected = (tag, "/tr")
        elif tag == "tr":
            if len(self.records[-1]) != len(self.records[0]):
                raise ValueError("row width")
            self.expected = ("/thead",) if len(self.records) == 1 else ("tr", "/tbody")
        elif tag == "thead":
            self.expected = ("tbody",)
        elif tag == "tbody":
            self.expected = ("/table",)
        else:
            self.expected = ()


def _document(response: HTTPResponse) -> str:
    content_type = response.getheader("Content-Type", "")
    if response.status != 200 or not re.fullmatch(
        r'text/html\s*;\s*charset\s*=\s*(?:"utf-8"|utf-8)', content_type, re.IGNORECASE
    ):
        raise ValueError("expected a UTF-8 HTML response")
    length = response.getheader("Content-Length")
    transfer = response.getheader("Transfer-Encoding")
    if response.getheader("Content-Encoding") is not None or (
        transfer is not None and (transfer.lower() != "chunked" or length is not None)
    ):
        raise ValueError("unexpected response encoding")
    if length is not None and (not length.isdecimal() or int(length) > _MAX_BYTES):
        raise ValueError("invalid content length")
    data = response.read(_MAX_BYTES + 1)
    if len(data) > _MAX_BYTES or (length is not None and len(data) != int(length)):
        raise ValueError("incomplete or oversized document")
    return data.decode("utf-8")


def fetch(url: str, table_id: str) -> list[list[str]]:
    """GET a local HTML table and return cells as text, including the header."""
    if not isinstance(table_id, str) or not re.fullmatch(r"[\w.:-]+", table_id):
        raise ValueError("invalid table id")
    # A literal host and HTTPConnection keep DNS, proxy settings and redirects out.
    target = re.fullmatch(r"http://127\.0\.0\.1:([1-9][0-9]{0,4})(/[a-zA-Z0-9._~/-]*)",
                          url if isinstance(url, str) else "")
    if not target or int(target[1]) > 65535:
        raise ValueError("expected a local HTTP endpoint")
    path = target[2]
    if "//" in path or {".", ".."}.intersection(path.split("/")):
        raise ValueError("invalid path")
    connection = HTTPConnection("127.0.0.1", int(target[1]), timeout=_TIMEOUT)
    try:
        connection.request("GET", path)
        with connection.getresponse() as response:
            html = _document(response)
    finally:
        connection.close()
    parser = _Table(table_id)
    parser.feed(html)
    parser.close()
    if parser.depth or parser.expected or not parser.records:
        raise ValueError("missing or incomplete table")
    return parser.records


def _expired(_signum, _frame):
    raise TimeoutError("web request exceeded deadline")


def main(arguments: list[str]) -> int:
    """Write a validated local snapshot and report only its public receipt."""
    if len(arguments) != 4 or set(arguments[::2]) != {"--config", "--output"}:
        print(json.dumps({"error": "INVALID_ARGUMENTS"}), file=sys.stderr)
        return 2
    options = dict(zip(arguments[::2], arguments[1::2]))
    try:
        script = Path(__file__).resolve()
        project = script.parents[1] if script.parent.name == "production" else Path.cwd()
        snapshot = runpy.run_path(str(script.with_name("snapshot.py")))
        config = snapshot["read_config"](project, options["--config"], {"url", "table_id"})
        # A socket timeout alone still permits a peer to drip bytes indefinitely.
        previous = signal.signal(signal.SIGALRM, _expired)
        signal.alarm(_TIMEOUT)
        try:
            records = fetch(config["url"], config["table_id"])
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
        receipt = snapshot["publish_bars"](project, options["--output"], records)
    except Exception as exc:
        code = getattr(exc, "public_code", "WEB_FETCH_FAILED")
        print(json.dumps({"error": code}), file=sys.stderr)
        return 1
    print(json.dumps(receipt))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

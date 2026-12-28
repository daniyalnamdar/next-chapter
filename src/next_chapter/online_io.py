"""Small verified-HTTPS and atomic JSON helpers for online integrations."""
import json
import os
import ssl
import tempfile
from pathlib import Path
from urllib.request import Request, HTTPSHandler, HTTPRedirectHandler, build_opener

import certifi


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('The source redirected unexpectedly. Check the configured feed URL.')


def download(url, maximum=4_000_000, *, accept='application/json, text/calendar;q=0.9', timeout=15):
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=certifi.where())
    opener = build_opener(HTTPSHandler(context=context), NoRedirects())
    request = Request(url, headers={'User-Agent': 'NextChapterLocal/1.0', 'Accept': accept})
    with opener.open(request, timeout=timeout) as response:
        body = response.read(maximum + 1)
        if len(body) > maximum:
            raise ValueError('The source response is too large.')
        return body


def download_json(url):
    return json.loads(download(url))


def read_json(path, fallback=None):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {} if fallback is None else fallback


def write_json(path, data):
    """Replace only after a complete write. Result is private to the local user."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as handle:
            temporary = handle.name
            os.chmod(temporary, 0o600)
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary and os.path.exists(temporary):
            os.unlink(temporary)

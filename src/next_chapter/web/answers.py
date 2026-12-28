"""What every request passes before a route sees it, and how the FastAPI routes read a request and answer it."""
import json
import logging
import re
import sqlite3
import unicodedata
from urllib.parse import quote
from zlib import adler32

from anyio import from_thread
from fastapi import Request, Response
from fastapi.responses import FileResponse
from starlette.convertors import IntegerConvertor, register_url_convertor
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.routing import Match

LOGGER = logging.getLogger('next_chapter.web.app')
TERMINAL = logging.StreamHandler()
TERMINAL.setFormatter(logging.Formatter('[%(asctime)s] %(levelname)s in %(module)s: %(message)s'))
LOGGER.addHandler(TERMINAL)
BODY_LIMIT = 2 * 1024 * 1024
TRUSTED_HOST = re.compile(r'(?:localhost|127\.0\.0\.1)(?::([1-9][0-9]{0,4}))?')
SAFETY_HEADERS = {
    'Cache-Control': 'no-store',
    'X-Content-Type-Options': 'nosniff',
    'Content-Security-Policy': "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' https://i.ytimg.com; object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
}
SENTENCES = {
    400: 'The browser (or proxy) sent a request that this server could not understand.',
    404: 'The requested URL was not found on the server. If you entered the URL manually please check your spelling and try again.',
    405: 'The method is not allowed for the requested URL.',
    413: 'The data value transmitted exceeds the capacity limit.',
    416: 'The server cannot provide the requested range.',
    500: 'The server encountered an internal error and was unable to complete your request. Either the server is overloaded or there is an error in the application.',
}
STORAGE_SENTENCE = 'Could not save or load data. Please retry; your form has been kept.'


class Number(IntegerConvertor):
    """A number in an address, in the digits of any script. A longer one is no number of ours: SQLite has no place for it."""
    regex = r'\d{1,19}'


register_url_convertor('int', Number())  # for every '{...:int}' in a route


class TooLarge(HTTPException):
    def __init__(self):
        super().__init__(413, SENTENCES[413])


def answer(value, status=200):
    """JSON with the names in order, no spaces and a line break at the end."""
    return Response(json.dumps(value, sort_keys=True, separators=(',', ':')) + '\n', status, media_type='application/json')


def refused(sentence, status):
    return answer({'error': sentence}, status)


def one_range(wanted, size):
    """Whether a Range header asks for one part that the file has. Starlette would refuse the others in plain text."""
    # Python reads no number of more than 4300 digits.
    match = re.fullmatch(r'bytes=\s*(?:([0-9]{1,4300})-([0-9]{0,4300})|-([0-9]{1,4300}))', wanted, re.I)
    if not match:
        return False
    first, last, tail = match.groups()
    return 0 < int(tail) <= size if tail else int(first) < size and (not last or int(first) <= int(last))


def file_answer(request, path, disposition):
    """A PDF under its own name, whole or the part that the browser asks for."""
    stat = path.stat()
    if 'range' in request.headers and not one_range(request.headers['range'], stat.st_size):
        raise HTTPException(416)
    plain = unicodedata.normalize('NFKD', path.name).encode('ascii', 'ignore').decode()
    name = plain if re.fullmatch(r'[\w.-]+', plain, re.ASCII) else f'"{plain}"'
    if plain != path.name:
        name += f"; filename*=UTF-8''{quote(path.name)}"
    return FileResponse(path, media_type='application/pdf', headers={
        'Content-Disposition': f'{disposition}; filename={name}',
        'ETag': f'"{stat.st_mtime}-{stat.st_size}-{adler32(str(path).encode())}"'})


def query(request, name, default=''):
    """One value from the address, the first when the name comes twice."""
    return next(iter(request.query_params.getlist(name)), default)


def json_body(request):
    """The JSON of a request, or None when it is not valid JSON. For a plain def route, which runs on a thread of its own."""
    try:
        return json.loads(from_thread.run(request.body))
    except ValueError:
        return None
    except ClientDisconnect:  # Half a body must not pass for an empty one.
        raise HTTPException(400) from None


def refusal(request):
    """The answer to a request that no route may see, or None. When two rules apply, their order here decides."""
    def header(name):
        return ','.join(request.headers.getlist(name))

    # No route may see HEAD: one that also writes could take it for a write.
    if request.method == 'HEAD':
        return refused('HEAD requests are not allowed.', 405)
    host, server = header('host'), request.scope.get('server')
    if 'host' not in request.headers and server:
        host = '{}:{}'.format(*server)
    host = host.removesuffix(':80')
    trusted = TRUSTED_HOST.fullmatch(host)
    foreign_host = None
    if not trusted or int(trusted[1] or 1) > 65535:
        foreign_host = refused(f'Host {host!r} is not trusted.', 400)
    if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
        origin = header('origin')
        if origin and (foreign_host or origin != f'{request.scope.get("scheme", "http")}://{host}'):
            return foreign_host or refused('Cross-origin writes are not allowed.', 403)
        kind = header('content-type').partition(';')[0].strip().lower()
        if kind != 'application/json' and not (kind.startswith('application/') and kind.endswith('+json')):
            return refused('Send application/json.', 400)
    return foreign_host


def too_long(length):
    """Whether a Content-Length is over BODY_LIMIT. Python refuses to read a number of thousands of digits, so those are not read."""
    return length.isdecimal() and (len(length) > 20 or int(length) > BODY_LIMIT)


def limited(request, receive):
    """The body as it arrives, up to BODY_LIMIT. It is refused only when a route reads it, so an unknown address stays a 404."""
    refuse = too_long(request.headers.get('content-length', ''))
    received = 0

    async def next_part():  # The one async def: a part can only be counted after waiting for it.
        nonlocal received
        if refuse:
            raise TooLarge()
        message = await receive()
        received += len(message.get('body', b''))
        if received > BODY_LIMIT:
            raise TooLarge()
        return message

    return next_part


class Guards:
    """Every request passes here first, and every answer gets the safety headers here."""

    def __init__(self, app):
        self.app = app

    def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return self.app(scope, receive, send)
        scope['method'] = scope['method'].upper()  # 'head' must not slip past the rules for 'HEAD', and 'patch' is a write like 'PATCH'.
        request = Request(scope)

        def safe_send(message):
            if message['type'] == 'http.response.start':
                MutableHeaders(scope=message).update(SAFETY_HEADERS)
            return send(message)

        return (refusal(request) or self.app)(scope, limited(request, receive), safe_send)


def http_error(request, error):
    if error.status_code == 405 and request.method == 'OPTIONS':  # It asks which methods an address has.
        methods = {method for route in request.app.routes if route.matches(request.scope)[0] != Match.NONE for method in route.methods}
        methods |= {'OPTIONS', 'HEAD'} if 'GET' in methods else {'OPTIONS'}
        return Response(headers={'Allow': ', '.join(sorted(methods))}, media_type='text/html')
    return refused(SENTENCES.get(error.status_code, error.detail), error.status_code)


def storage_error(_request, error):
    LOGGER.error('Database error: %s', error)
    return refused(STORAGE_SENTENCE, 503)


def server_error(request, error):
    LOGGER.error('Exception on %s [%s]', request.scope['path'], request.method, exc_info=error)
    return refused(SENTENCES[500], 500)


ERRORS = {HTTPException: http_error, sqlite3.Error: storage_error}

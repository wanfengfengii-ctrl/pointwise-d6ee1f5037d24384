import json
import re
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener


class Problem(ValueError):
    def __init__(self, reason, status=422, **details):
        super().__init__(reason)
        self.reason = reason
        self.status = status
        self.details = details

    def payload(self):
        result = {'status': 'rejected', 'reason': self.reason}
        if self.details:
            result['details'] = self.details
        return result


class Pending(Problem):
    """A request that is accepted for later retry but has no terminal result yet."""

    def __init__(self, **payload):
        super().__init__('pending', 202)
        self._payload = {'status': 'pending', **payload}

    def payload(self):
        return self._payload


def loopback_origin(value, field):
    if not isinstance(value, str):
        raise Problem('invalid_url', 400, field=field)
    parts = urlsplit(value)
    if (parts.scheme != 'http' or parts.hostname not in ('127.0.0.1', 'localhost')
            or parts.username is not None or parts.path not in ('', '/')
            or parts.query or parts.fragment):
        raise Problem('invalid_url', 400, field=field)
    return value


def fields(value, required, optional=()):
    if not isinstance(value, dict):
        raise Problem('expected_object')
    required = set(required)
    missing = required - value.keys()
    unexpected = value.keys() - required - set(optional)
    if missing or unexpected:
        raise Problem('invalid_fields', missing=sorted(missing), unexpected=sorted(unexpected))
    return value


def sequence(value):
    if not isinstance(value, list):
        raise Problem('expected_array')
    return value


def identifier(value, field):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,79}', value):
        raise Problem('invalid_identifier', field=field)
    return value


def nonempty_text(value, field):
    if not isinstance(value, str) or not value:
        raise Problem('invalid_text', field=field)
    try:
        value.encode('utf-8')
    except UnicodeError as error:
        raise Problem('invalid_text', field=field) from error
    return value


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(',', ':'))


def _invalid_constant(value):
    raise ValueError(value)


def decode(value):
    return json.loads(value, parse_constant=_invalid_constant)


@contextmanager
def transaction(database, *, write=False):
    db = sqlite3.connect(database, isolation_level=None, timeout=5)
    db.row_factory = sqlite3.Row
    try:
        db.execute('PRAGMA foreign_keys = ON')
        db.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


class LocalServer(ThreadingHTTPServer):
    def __init__(self, handler, database, port, formal_url=None):
        self.database = database
        self.formal_url = formal_url
        super().__init__(('127.0.0.1', port), handler)


class JsonHandler(BaseHTTPRequestHandler):
    def _read_body(self):
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0:
                raise ValueError('missing body')
            data = self.rfile.read(length)
            if len(data) != length:
                raise ValueError('incomplete body')
            return decode(data.decode('utf-8'))
        except (UnicodeError, ValueError) as error:
            raise Problem('invalid_json', 400) from error

    def _respond(self):
        try:
            path = tuple(urlsplit(self.path).path.strip('/').split('/'))
            body = self._read_body() if self.command in ('POST', 'PATCH') else None
            result = self.route(self.command, path, body)
            status = 200
        except Problem as error:
            status, result = error.status, error.payload()
        payload = encode(result).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _respond
    do_POST = _respond
    do_PATCH = _respond

    def log_message(self, format, *args):
        pass


def request_json(base_url, path, method='GET', body=None):
    data = None if body is None else encode(body).encode('utf-8')
    request = Request(base_url.rstrip('/') + path, data=data, method=method,
                      headers={'Content-Type': 'application/json', 'Accept': 'application/json'})
    opener = build_opener(ProxyHandler({}))
    try:
        response = opener.open(request, timeout=5)
    except HTTPError as error:
        response = error
    with response:
        return response.code, decode(response.read().decode('utf-8'))


@contextmanager
def running_server(server):
    thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02})
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}'
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

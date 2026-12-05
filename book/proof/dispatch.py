from dataclasses import dataclass

from book.common import Problem, decode, encode


@dataclass(frozen=True)
class ProofOperation:
    request: dict
    packet: dict


def build_operation(opening, request, entry, data):
    packet = {
        'version': 1,
        'round': opening.round_id,
        'proof': opening.proof,
        'station': opening.station,
        'op': request['op'],
        'kind': request['kind'],
        'data': {**data, 'target': {'entry': entry.entry, 'birth': entry.birth}},
    }
    return ProofOperation(request, packet)


def record_operation(db, operation):
    packet = operation.packet
    db.execute('INSERT INTO proof_operations VALUES (?, ?, ?, ?)',
               (packet['op'], packet['proof'], encode(operation.request), encode(packet)))


def read_operation(db, op):
    row = db.execute('SELECT request, packet FROM proof_operations WHERE op = ?', (op,)).fetchone()
    return ProofOperation(decode(row['request']), decode(row['packet'])) if row else None


def match_operation_request(operation, request):
    if encode(operation.request) != encode(request):
        raise Problem('operation_conflict', 409)
    return operation


def init_dispatch_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS proof_operations (
        op TEXT PRIMARY KEY,
        proof TEXT NOT NULL REFERENCES openings(proof),
        request TEXT NOT NULL,
        packet TEXT NOT NULL
    )''')

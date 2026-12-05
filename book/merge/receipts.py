from dataclasses import dataclass

from book.common import Problem, decode, encode


@dataclass(frozen=True)
class Receipt:
    op: str
    round_id: str
    proof: str
    request: dict
    result: dict
    dependency: str | None


def _read(row):
    return Receipt(row['op'], row['round_id'], row['proof'], decode(row['request']),
                   decode(row['result']), row['dependency'])


def compare_request(receipt, request):
    if encode(receipt.request) != encode(request):
        raise Problem('operation_conflict', 409)


def read_receipt(db, op):
    row = db.execute('SELECT * FROM receipts WHERE op = ?', (op,)).fetchone()
    return _read(row) if row else None


def save_pending_receipt(db, request, result, dependency):
    db.execute('''INSERT INTO receipts (op, round_id, proof, request, status, result, dependency)
                  VALUES (?, ?, ?, ?, 'pending', ?, ?) ON CONFLICT(op) DO NOTHING''',
               (request['op'], request['round'], request['proof'], encode(request), encode(result), dependency))
    return result


def finish_receipt(db, request, result):
    db.execute('''INSERT INTO receipts (op, round_id, proof, request, status, result)
                  VALUES (?, ?, ?, ?, ?, ?)
                  ON CONFLICT(op) DO UPDATE SET status = excluded.status, result = excluded.result''',
               (request['op'], request['round'], request['proof'], encode(request),
                result['status'], encode(result)))
    return result


def discard_receipt(db, op):
    """Remove a non-terminal pending receipt so a later rule can refuse the op outright."""
    db.execute("DELETE FROM receipts WHERE op = ? AND status = 'pending'", (op,))


def list_copy_dependents(db, op):
    rows = db.execute("SELECT * FROM receipts WHERE dependency = ? AND status = 'pending' ORDER BY op", (op,))
    return [_read(row) for row in rows]


def list_open_receipts(db, round_id):
    rows = db.execute("SELECT op FROM receipts WHERE round_id = ? AND status = 'pending' ORDER BY op", (round_id,))
    return [row['op'] for row in rows]


def init_receipt_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS receipts (
        op TEXT PRIMARY KEY,
        round_id TEXT NOT NULL REFERENCES layout_rounds(round_id),
        proof TEXT NOT NULL REFERENCES proof_grants(proof),
        request TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'accepted', 'rejected')),
        result TEXT NOT NULL,
        dependency TEXT
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS receipts_round_status ON receipts (round_id, status, op)')
    db.execute('CREATE INDEX IF NOT EXISTS receipts_dependency_status ON receipts (dependency, status, op)')

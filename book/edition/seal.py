from dataclasses import asdict, dataclass

from book.common import Problem, decode, encode, fields, identifier
from book.edition.eligibility import assess_seal_eligibility
from book.layout.rounds import read_round
from book.merge import swaps


@dataclass(frozen=True)
class SealReceipt:
    request: str
    round_id: str
    result: dict


@dataclass(frozen=True)
class SealedEdition:
    edition: str
    seal: dict
    preview: dict


def read_seal_receipt(db, request):
    row = db.execute('SELECT round_id, result FROM seal_requests WHERE request = ?', (request,)).fetchone()
    return SealReceipt(request, row['round_id'], decode(row['result'])) if row else None


def read_sealed_record(db, edition):
    row = db.execute('''SELECT edition, preview, result FROM sealed_editions
                        JOIN seal_requests USING (request) WHERE edition = ?''', (edition,)).fetchone()
    return SealedEdition(edition, decode(row['result']), decode(row['preview'])) if row else None


def is_round_sealed(db, round_id):
    return db.execute('SELECT 1 FROM sealed_editions WHERE round_id = ?', (round_id,)).fetchone() is not None


def _save_request(db, receipt):
    db.execute('''INSERT INTO seal_requests (request, round_id, status, result) VALUES (?, ?, ?, ?)
                  ON CONFLICT(request) DO UPDATE SET status = excluded.status, result = excluded.result''',
               (receipt.request, receipt.round_id, receipt.result['status'], encode(receipt.result)))


def seal_edition(db, raw):
    fields(raw, ('round', 'request'))
    request = identifier(raw['request'], 'request')
    round_id = identifier(raw['round'], 'round')
    existing = read_seal_receipt(db, request)
    if existing:
        if existing.round_id != round_id:
            raise Problem('seal_request_conflict', 409)
        if existing.result['status'] != 'pending':
            return existing
    read_round(db, round_id)
    if is_round_sealed(db, round_id):
        raise Problem('round_sealed', 409)
    pending = swaps.list_pending_swap_ids(db, round_id)
    if pending:
        # Handoff still in flight; the request is recorded and retried once it settles.
        result = {'request': request, 'round': round_id,
                  'status': 'pending', 'open': pending}
        _save_request(db, SealReceipt(request, round_id, result))
        return SealReceipt(request, round_id, result)
    eligibility = assess_seal_eligibility(db, round_id)
    result = {'request': request, 'round': round_id}
    if eligibility.open_operations:
        result.update(status='pending', open=eligibility.open_operations)
        receipt = SealReceipt(request, round_id, result)
        _save_request(db, receipt)
        return receipt

    edition = f'print-{round_id}'
    result.update(status='sealed', edition=edition)
    receipt = SealReceipt(request, round_id, result)
    _save_request(db, receipt)
    db.execute('INSERT INTO sealed_editions VALUES (?, ?, ?, ?)',
               (edition, round_id, request, encode(asdict(eligibility.preview))))
    other_requests = db.execute("SELECT request FROM seal_requests WHERE round_id = ? AND status = 'pending'",
                                (round_id,)).fetchall()
    for row in other_requests:
        other = row['request']
        _save_request(db, SealReceipt(other, round_id, {'request': other, 'round': round_id,
                                                       'status': 'rejected', 'reason': 'round_sealed'}))
    return receipt


def init_seal_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS seal_requests (
        request TEXT PRIMARY KEY,
        round_id TEXT NOT NULL REFERENCES layout_rounds(round_id),
        status TEXT NOT NULL CHECK (status IN ('pending', 'sealed', 'rejected')),
        result TEXT NOT NULL
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS sealed_editions (
        edition TEXT PRIMARY KEY,
        round_id TEXT NOT NULL UNIQUE REFERENCES layout_rounds(round_id),
        request TEXT NOT NULL UNIQUE REFERENCES seal_requests(request),
        preview TEXT NOT NULL
    )''')

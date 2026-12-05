from contextlib import contextmanager
import sqlite3

from book.common import Problem, decode, encode, fields, identifier, loopback_origin, request_json, sequence, transaction
from book.layout.rounds import read_round
from book.merge.receipts import read_receipt

# A swap is at most registered once per round: one unsealed round can host one swap.
_SCHEMA = '''
CREATE TABLE IF NOT EXISTS swaps (
    swap_id TEXT PRIMARY KEY,
    round_id TEXT NOT NULL,
    entry TEXT NOT NULL,
    request TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'swapped')),
    result TEXT,
    UNIQUE (round_id)
);
CREATE TABLE IF NOT EXISTS swap_desks (
    swap_id TEXT NOT NULL,
    rank INTEGER NOT NULL,
    proof TEXT NOT NULL,
    station TEXT NOT NULL,
    url TEXT NOT NULL,
    from_op TEXT,
    handoff TEXT NOT NULL,
    PRIMARY KEY (swap_id, proof),
    UNIQUE (swap_id, rank)
);
CREATE TABLE IF NOT EXISTS swap_old_ops (
    swap_id TEXT NOT NULL,
    proof TEXT NOT NULL,
    op TEXT NOT NULL,
    PRIMARY KEY (swap_id, op)
);
'''


def init_swap_schema(db):
    db.executescript(_SCHEMA)


@contextmanager
def _bad_request_as_400():
    try:
        yield
    except Problem as error:
        if error.status == 422:
            error.status = 400
        raise


def parse_swap_request(raw):
    """Validate the wire shape of a swap request. Business checks live in register_swap."""
    with _bad_request_as_400():
        fields(raw, ('swap', 'round', 'entry', 'desks'))
        swap_id = identifier(raw['swap'], 'swap')
        round_id = identifier(raw['round'], 'round')
        entry = identifier(raw['entry'], 'entry')
        desks = sequence(raw['desks'])
        if len(desks) != 2:
            raise Problem('invalid_desks', 400)
        parsed = []
        for desk in sequence(raw['desks']):
            fields(desk, ('proof', 'url'))
            proof = identifier(desk['proof'], 'proof')
            url = loopback_origin(desk['url'], 'url')
            parsed.append({'proof': proof, 'url': url})
    return {'swap': swap_id, 'round': round_id, 'entry': entry, 'desks': parsed}


def _read_grant(db, proof):
    row = db.execute('SELECT round_id, station, fixed FROM proof_grants WHERE proof = ?', (proof,)).fetchone()
    if row is None:
        return None
    return {'round': row['round_id'], 'station': row['station'], 'fixed': decode(row['fixed'])}


def _grant_contains_entry(grant, entry):
    return any(item['entry'] == entry
               for page in grant['fixed']['pages']
               for column in page['columns']
               for item in column['entries'])


def register_swap(db, request):
    """Validate against the formal store and persist a pending swap. Returns (row, is_new)."""
    swap_id = request['swap']
    existing = read_swap_row(db, swap_id)
    if existing is not None:
        if existing['request'] != encode(request):
            raise Problem('swap_conflict', 409)
        return existing, False

    read_round(db, request['round'])
    if db.execute('SELECT 1 FROM sealed_editions WHERE round_id = ?', (request['round'],)).fetchone():
        raise Problem('round_sealed', 409)

    desks = request['desks']
    proofs = [desk['proof'] for desk in desks]
    if len(set(proofs)) != 2:
        raise Problem('same_desk', 409)

    grants = []
    for desk in desks:
        grant = _read_grant(db, desk['proof'])
        if grant is None:
            raise Problem('unknown_proof', 404)
        if grant['round'] != request['round']:
            raise Problem('swap_round_conflict', 409)
        if not _grant_contains_entry(grant, request['entry']):
            raise Problem('unknown_swap_entry', 404)
        grants.append(grant)
    if grants[0]['station'] == grants[1]['station']:
        raise Problem('same_desk', 409)

    db.execute('INSERT INTO swaps (swap_id, round_id, entry, request, status) VALUES (?, ?, ?, ?, ?)',
               (swap_id, request['round'], request['entry'], encode(request), 'pending'))
    db.executemany('''INSERT INTO swap_desks (swap_id, rank, proof, station, url, handoff)
                      VALUES (?, ?, ?, ?, ?, ?)''',
                   ((swap_id, rank, desk['proof'], grant['station'], desk['url'],
                     encode({'swap': swap_id, 'from_proof': desk['proof'], 'from_op': None}))
                    for rank, (desk, grant) in enumerate(zip(desks, grants))))
    return read_swap_row(db, swap_id), True


def read_swap_row(db, swap_id):
    row = db.execute('SELECT * FROM swaps WHERE swap_id = ?', (swap_id,)).fetchone()
    if row is None:
        return None
    return {'swap': row['swap_id'], 'round': row['round_id'], 'entry': row['entry'],
            'request': row['request'], 'status': row['status'],
            'result': decode(row['result']) if row['result'] else None}


def list_swap_desks(db, swap_id):
    rows = db.execute('SELECT * FROM swap_desks WHERE swap_id = ? ORDER BY rank', (swap_id,))
    return [dict(row) for row in rows]


def _desk_for(db, swap_id, proof):
    row = db.execute('SELECT * FROM swap_desks WHERE swap_id = ? AND proof = ?',
                     (swap_id, proof)).fetchone()
    return dict(row) if row else None


def complete_swap(db, swap_id, prepares):
    """Persist the exchanged handoffs and the lists of pre-swap edit ops.

    prepares holds each desk's own handover, ordered by desk rank. A desk's
    recorded handoff names the other desk as the source of the text it now holds.
    """
    own = {prepare['proof']: prepare for prepare in prepares}
    for prepare in prepares:
        for desk in list_swap_desks(db, swap_id):
            if desk['proof'] == prepare['proof']:
                continue
            source = own[desk['proof']]
            handoff = {'swap': swap_id, 'from_proof': desk['proof'],
                       'from_op': source['from_op']}
            db.execute('''UPDATE swap_desks SET from_op = ?, handoff = ?
                          WHERE swap_id = ? AND proof = ?''',
                       (source['from_op'], encode(handoff), swap_id, prepare['proof']))
        db.executemany('INSERT OR IGNORE INTO swap_old_ops VALUES (?, ?, ?)',
                       ((swap_id, prepare['proof'], op) for op in prepare['old_ops']))
    result = {'swap': swap_id, 'status': 'swapped'}
    db.execute("UPDATE swaps SET status = 'swapped', result = ? WHERE swap_id = ?",
               (encode(result), swap_id))
    return result


def read_swap_status(db, swap_id):
    row = read_swap_row(db, swap_id)
    if row is None:
        raise Problem('unknown_swap', 404)
    if row['status'] == 'swapped':
        return 200, row['result']
    return 202, {'swap': swap_id, 'status': 'pending'}


def find_pending_swap(db, round_id, proof, entry):
    row = db.execute('''SELECT swaps.swap_id FROM swaps
                        JOIN swap_desks ON swap_desks.swap_id = swaps.swap_id
                        WHERE swaps.round_id = ? AND swaps.status = 'pending'
                          AND swaps.entry = ? AND swap_desks.proof = ?''',
                     (round_id, entry, proof)).fetchone()
    return row['swap_id'] if row else None


def is_stale_old_op(db, round_id, proof, entry, op):
    """True when op is a pre-swap edit from this desk for this entry, not yet formally closed."""
    row = db.execute('''SELECT swap_old_ops.swap_id FROM swap_old_ops
                        JOIN swaps ON swaps.swap_id = swap_old_ops.swap_id
                        JOIN swap_desks ON swap_desks.swap_id = swaps.swap_id
                                         AND swap_desks.proof = swap_old_ops.proof
                        WHERE swaps.round_id = ? AND swaps.entry = ?
                          AND swap_old_ops.proof = ? AND swap_old_ops.op = ?''',
                     (round_id, entry, proof, op)).fetchone()
    if row is None:
        return False
    receipt = read_receipt(db, op)
    return receipt is None or receipt.result.get('status') == 'pending'


def find_handoff(db, round_id, proof, entry):
    row = db.execute('''SELECT swap_desks.handoff FROM swaps
                        JOIN swap_desks ON swap_desks.swap_id = swaps.swap_id
                        WHERE swaps.round_id = ? AND swaps.entry = ? AND swaps.status = 'swapped'
                          AND swap_desks.proof = ?''',
                     (round_id, entry, proof)).fetchone()
    return decode(row['handoff']) if row else None


def has_pending_swap(db, round_id):
    return db.execute("SELECT 1 FROM swaps WHERE round_id = ? AND status = 'pending'",
                      (round_id,)).fetchone() is not None


def list_pending_swap_ids(db, round_id):
    rows = db.execute("SELECT swap_id FROM swaps WHERE round_id = ? AND status = 'pending' ORDER BY swap_id",
                      (round_id,))
    return [row['swap_id'] for row in rows]


def run_swap(database, request):
    """Drive a swap across the two proof services, persisting progress after each step."""
    try:
        with transaction(database, write=True) as db:
            row, _ = register_swap(db, request)
    except sqlite3.IntegrityError as error:
        # A concurrent registration already claimed this round or swap id.
        raise Problem('swap_conflict', 409) from error
    swap_id = row['swap']
    with transaction(database, write=True) as db:
        desks = list_swap_desks(db, row['swap'])
    if row['status'] == 'swapped':
        return 200, row['result']

    prepares = []
    for desk in desks:
        with transaction(database, write=True) as db:
            saved = _desk_for(db, swap_id, desk['proof'])
        body = {'swap': swap_id, 'round': row['round'], 'entry': row['entry'],
                'proof': desk['proof'], 'station': saved['station']}
        try:
            status, reply = request_json(desk['url'], '/swaps/prepare', 'POST', body)
        except (OSError, ValueError):
            return 202, {'swap': swap_id, 'status': 'pending'}
        if status != 200:
            return 202, {'swap': swap_id, 'status': 'pending'}
        prepares.append(reply)

    # Each desk receives the body the other desk actually handed over.
    paired = [
        (desks[0], prepares[1]),
        (desks[1], prepares[0]),
    ]
    for desk, prepare in paired:
        with transaction(database, write=True) as db:
            saved = _desk_for(db, swap_id, desk['proof'])
        body = {'swap': swap_id, 'round': row['round'], 'entry': row['entry'],
                'proof': desk['proof'], 'station': saved['station'],
                'text': prepare['text'], 'from_proof': prepare['proof'],
                'from_op': prepare['from_op']}
        try:
            status, reply = request_json(desk['url'], '/swaps/commit', 'POST', body)
        except (OSError, ValueError):
            return 202, {'swap': swap_id, 'status': 'pending'}
        if status != 200 or reply.get('status') != 'swapped':
            return 202, {'swap': swap_id, 'status': 'pending'}

    with transaction(database, write=True) as db:
        latest = read_swap_row(db, swap_id)
        if latest['status'] == 'swapped':
            return 200, latest['result']
        # Persist each desk's own handover snapshot next to the desk that produced it.
        result = complete_swap(db, swap_id, prepares)
    return 200, result

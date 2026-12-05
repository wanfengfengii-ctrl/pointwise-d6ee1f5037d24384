from dataclasses import replace

from book.common import Problem, decode, encode, fields, identifier
from book.proof.draft import read_draft, set_draft_handoff, write_draft_entry
from book.proof.opening import read_opening


def init_handoff_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS swap_handoffs (
        swap_id TEXT NOT NULL,
        proof TEXT NOT NULL,
        entry TEXT NOT NULL,
        station TEXT NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('prepared', 'swapped')),
        text TEXT NOT NULL,
        from_op TEXT,
        handoff TEXT NOT NULL,
        PRIMARY KEY (swap_id, proof)
    )''')


def _read_handoff(db, swap_id, proof):
    row = db.execute('SELECT * FROM swap_handoffs WHERE swap_id = ? AND proof = ?',
                     (swap_id, proof)).fetchone()
    return dict(row) if row else None


def _eligible_edit_ops(db, proof, entry):
    rows = db.execute('SELECT op, packet FROM proof_operations WHERE proof = ? ORDER BY rowid', (proof,))
    ops = []
    for row in rows:
        packet = decode(row['packet'])
        if packet['kind'] == 'edit' and packet['data']['target']['entry'] == entry:
            ops.append(row['op'])
    return ops


def prepare_swap(db, raw):
    fields(raw, ('swap', 'round', 'entry', 'proof', 'station'))
    swap_id = identifier(raw['swap'], 'swap')
    round_id = identifier(raw['round'], 'round')
    entry = identifier(raw['entry'], 'entry')
    proof = identifier(raw['proof'], 'proof')
    station = identifier(raw['station'], 'station')

    opening = read_opening(db, proof)
    if opening.round_id != round_id or opening.station != station:
        raise Problem('proof_conflict', 409)

    existing = _read_handoff(db, swap_id, proof)
    if existing is not None:
        if existing['entry'] != entry:
            raise Problem('swap_conflict', 409)
        # Idempotent resume: a formal service re-driving the swap re-reads the same snapshot.
        return {'swap': swap_id, 'proof': proof, 'station': station, 'entry': entry,
                'text': existing['text'], 'from_op': existing['from_op'],
                'old_ops': decode(existing['handoff']) if existing['status'] == 'prepared' else []}

    draft = {item.entry: item for item in read_draft(db, proof)}
    if entry not in draft:
        raise Problem('unknown_draft_entry', 404, entry=entry)
    item = draft[entry]
    old_ops = _eligible_edit_ops(db, proof, entry)
    from_op = old_ops[-1] if old_ops else None
    db.execute('''INSERT INTO swap_handoffs
                  (swap_id, proof, entry, station, status, text, from_op, handoff)
                  VALUES (?, ?, ?, ?, 'prepared', ?, ?, ?)''',
               (swap_id, proof, entry, station, item.text, from_op, encode(old_ops)))
    return {'swap': swap_id, 'proof': proof, 'station': station, 'entry': entry,
            'text': item.text, 'from_op': from_op, 'old_ops': old_ops}


def commit_swap(db, raw):
    fields(raw, ('swap', 'round', 'entry', 'proof', 'station', 'text', 'from_proof', 'from_op'))
    swap_id = identifier(raw['swap'], 'swap')
    round_id = identifier(raw['round'], 'round')
    entry = identifier(raw['entry'], 'entry')
    proof = identifier(raw['proof'], 'proof')
    station = identifier(raw['station'], 'station')
    from_proof = identifier(raw['from_proof'], 'from_proof')
    text = raw['text']
    if not isinstance(text, str) or not text:
        raise Problem('invalid_text', 400, field='text')
    from_op = raw['from_op']
    if from_op is not None:
        identifier(from_op, 'from_op')

    opening = read_opening(db, proof)
    if opening.round_id != round_id or opening.station != station:
        raise Problem('proof_conflict', 409)

    handoff = {'swap': swap_id, 'from_proof': from_proof, 'from_op': from_op}
    existing = _read_handoff(db, swap_id, proof)
    if existing is not None:
        if existing['entry'] != entry:
            raise Problem('swap_conflict', 409)
        if existing['status'] == 'swapped':
            committed = decode(existing['handoff'])
            if committed != handoff:
                raise Problem('swap_conflict', 409)
            return {'swap': swap_id, 'proof': proof, 'status': 'swapped'}
    else:
        raise Problem('swap_not_prepared', 409)
    draft = {item.entry: item for item in read_draft(db, proof)}
    if entry not in draft:
        raise Problem('unknown_draft_entry', 404, entry=entry)
    current = draft[entry]
    write_draft_entry(db, proof, replace(current, text=text))
    set_draft_handoff(db, proof, entry, handoff)
    db.execute('''UPDATE swap_handoffs SET status = 'swapped', text = ?, from_op = ?, handoff = ?
                  WHERE swap_id = ? AND proof = ?''',
               (text, from_op, encode(handoff), swap_id, proof))
    return {'swap': swap_id, 'proof': proof, 'status': 'swapped'}

from dataclasses import dataclass


@dataclass(frozen=True)
class DraftEntry:
    entry: str
    column: str
    rank: int
    text: str
    source: str
    root: str
    revision: str
    origin: str | None
    birth: str | None = None
    layout_op: str | None = None
    handoff: dict | None = None


def create_draft(db, proof, preview):
    for page in preview['pages']:
        for column in page['columns']:
            for rank, entry in enumerate(column['entries']):
                write_draft_entry(db, proof, DraftEntry(
                    entry['entry'], column['column'], rank, entry['text'], entry['source'],
                    entry['root'], entry['revision'], entry['origin'],
                ))


def read_draft(db, proof):
    rows = db.execute('''SELECT entry, column_id AS "column", rank, text, source, root,
                                revision, origin, birth, layout_op, handoff
                         FROM draft_entries WHERE proof = ? ORDER BY column_id, rank''', (proof,))
    return [DraftEntry(row['entry'], row['column'], row['rank'], row['text'], row['source'],
                       row['root'], row['revision'], row['origin'], row['birth'],
                       row['layout_op'], _decode_handoff(row['handoff'])) for row in rows]


def _decode_handoff(value):
    if value is None:
        return None
    from book.common import decode
    return decode(value)


def write_draft_entry(db, proof, item):
    """Ordinary edits never touch a recorded swap handoff; pass handoff explicitly to change it."""
    if item.handoff is not None:
        db.execute('''INSERT INTO draft_entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                      ON CONFLICT(proof, entry) DO UPDATE SET
                      column_id = excluded.column_id, rank = excluded.rank, text = excluded.text,
                      layout_op = excluded.layout_op, handoff = excluded.handoff''',
                   (proof, item.entry, item.column, item.rank, item.text, item.source, item.root,
                    item.revision, item.origin, item.birth, item.layout_op, _encode_handoff(item.handoff)))
    else:
        db.execute('''INSERT INTO draft_entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                      ON CONFLICT(proof, entry) DO UPDATE SET
                      column_id = excluded.column_id, rank = excluded.rank, text = excluded.text,
                      layout_op = excluded.layout_op''',
                   (proof, item.entry, item.column, item.rank, item.text, item.source, item.root,
                    item.revision, item.origin, item.birth, item.layout_op))


def _encode_handoff(value):
    from book.common import encode
    return encode(value)


def set_draft_handoff(db, proof, entry, handoff):
    from book.common import encode
    db.execute('UPDATE draft_entries SET handoff = ? WHERE proof = ? AND entry = ?',
               (encode(handoff), proof, entry))


def init_draft_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS draft_entries (
        proof TEXT NOT NULL REFERENCES openings(proof),
        entry TEXT NOT NULL,
        column_id TEXT NOT NULL,
        rank INTEGER NOT NULL,
        text TEXT NOT NULL,
        source TEXT NOT NULL,
        root TEXT NOT NULL,
        revision TEXT NOT NULL,
        origin TEXT,
        birth TEXT,
        layout_op TEXT,
        handoff TEXT,
        PRIMARY KEY (proof, entry),
        UNIQUE (proof, column_id, rank)
    )''')
    columns = {row['name'] for row in db.execute('PRAGMA table_info(draft_entries)')}
    if columns and 'handoff' not in columns:
        db.execute('ALTER TABLE draft_entries ADD COLUMN handoff TEXT')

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
                                revision, origin, birth, layout_op
                         FROM draft_entries WHERE proof = ? ORDER BY column_id, rank''', (proof,))
    return [DraftEntry(**row) for row in rows]


def write_draft_entry(db, proof, item):
    db.execute('''INSERT INTO draft_entries VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                  ON CONFLICT(proof, entry) DO UPDATE SET
                  column_id = excluded.column_id, rank = excluded.rank, text = excluded.text,
                  layout_op = excluded.layout_op''',
               (proof, item.entry, item.column, item.rank, item.text, item.source, item.root,
                item.revision, item.origin, item.birth, item.layout_op))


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
        PRIMARY KEY (proof, entry),
        UNIQUE (proof, column_id, rank)
    )''')

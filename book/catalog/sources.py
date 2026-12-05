from dataclasses import dataclass

from book.common import Problem, nonempty_text


@dataclass(frozen=True)
class SourceRecord:
    entry: str
    revision: str
    source: str


def validate_source(record):
    if not nonempty_text(record.source, 'source').strip():
        raise Problem('missing_source', entry=record.entry)
    return record


def read_source(db, entry, revision):
    row = db.execute('''SELECT entry, revision, source FROM original_sources
                        WHERE entry = ? AND revision = ?''', (entry, revision)).fetchone()
    return SourceRecord(**row) if row else None


def save_source(db, record):
    existing = read_source(db, record.entry, record.revision)
    if existing is None:
        db.execute('INSERT INTO original_sources VALUES (?, ?, ?)',
                   (record.entry, record.revision, record.source))
    elif existing != record:
        raise Problem('source_conflict', 409, entry=record.entry, revision=record.revision)


def init_source_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS original_sources (
        entry TEXT NOT NULL,
        revision TEXT NOT NULL,
        source TEXT NOT NULL,
        PRIMARY KEY (entry, revision),
        FOREIGN KEY (entry, revision) REFERENCES original_revisions(entry, revision)
    )''')

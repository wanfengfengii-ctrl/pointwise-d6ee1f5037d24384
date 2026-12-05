from dataclasses import dataclass


@dataclass(frozen=True)
class Placement:
    entry: str
    column: str
    rank: int


_SELECT = 'SELECT entry, column_id AS "column", rank FROM positions WHERE round_id = ?'


def read_position(db, round_id, entry):
    row = db.execute(_SELECT + ' AND entry = ?', (round_id, entry)).fetchone()
    return Placement(**row) if row else None


def list_positions(db, round_id, column=None):
    if column is None:
        rows = db.execute(_SELECT + ' ORDER BY column_id, rank', (round_id,))
    else:
        rows = db.execute(_SELECT + ' AND column_id = ? ORDER BY rank', (round_id, column))
    return [Placement(**row) for row in rows]


def save_positions(db, round_id, placements):
    db.executemany('INSERT INTO positions (round_id, entry, column_id, rank) VALUES (?, ?, ?, ?)',
                   ((round_id, item.entry, item.column, item.rank) for item in placements))


def _next_rank(db, round_id, column):
    return db.execute('''SELECT COALESCE(MAX(rank), -1) + 1 FROM positions
                         WHERE round_id = ? AND column_id = ?''', (round_id, column)).fetchone()[0]


def insert_position(db, round_id, entry, column):
    placement = Placement(entry, column, _next_rank(db, round_id, column))
    save_positions(db, round_id, [placement])
    return placement


def move_position(db, round_id, entry, column):
    rank = _next_rank(db, round_id, column)
    db.execute('UPDATE positions SET column_id = ?, rank = ? WHERE round_id = ? AND entry = ?',
               (column, rank, round_id, entry))
    return Placement(entry, column, rank)


def init_placement_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS positions (
        round_id TEXT NOT NULL,
        entry TEXT NOT NULL,
        column_id TEXT NOT NULL,
        rank INTEGER NOT NULL,
        PRIMARY KEY (round_id, entry),
        UNIQUE (round_id, column_id, rank),
        FOREIGN KEY (round_id, column_id) REFERENCES columns(round_id, column_id)
    )''')

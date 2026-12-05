from dataclasses import dataclass

from book.common import Problem, decode, encode, fields, identifier
from book.proof.draft import create_draft, init_draft_schema


@dataclass(frozen=True)
class ProofOpening:
    proof: str
    round_id: str
    station: str
    fixed: dict


def read_opening(db, proof):
    row = db.execute('SELECT round_id, station, fixed FROM openings WHERE proof = ?', (proof,)).fetchone()
    if row is None:
        raise Problem('unknown_proof', 404)
    return ProofOpening(proof, row['round_id'], row['station'], decode(row['fixed']))


def open_proof(db, raw, load_preview):
    fields(raw, ('proof', 'round', 'station'))
    proof = identifier(raw['proof'], 'proof')
    round_id = identifier(raw['round'], 'round')
    station = identifier(raw['station'], 'station')
    if db.execute('SELECT 1 FROM openings WHERE proof = ?', (proof,)).fetchone():
        opening = read_opening(db, proof)
        if (opening.round_id, opening.station) != (round_id, station):
            raise Problem('proof_conflict', 409)
        return opening
    fixed = load_preview(round_id, proof, station)
    db.execute('INSERT INTO openings VALUES (?, ?, ?, ?)', (proof, round_id, station, encode(fixed)))
    create_draft(db, proof, fixed)
    return ProofOpening(proof, round_id, station, fixed)


def init_opening_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS openings (
        proof TEXT PRIMARY KEY,
        round_id TEXT NOT NULL,
        station TEXT NOT NULL,
        fixed TEXT NOT NULL
    )''')
    init_draft_schema(db)

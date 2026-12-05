from dataclasses import asdict, dataclass

from book.common import Pending, Problem, decode, encode, fields, identifier, nonempty_text
from book.layout.placement import read_position
from book.layout.rounds import read_round
from book.merge.placement import accept_copy, accept_move
from book.merge.receipts import (compare_request, discard_receipt, finish_receipt, init_receipt_schema,
                                 list_copy_dependents, read_receipt, save_pending_receipt)
from book.merge import swaps
from book.merge.text import accept_text_edit


_DATA_FIELDS = {
    'edit': ('target', 'text', 'column', 'layout_op'),
    'cut': ('target', 'column', 'text_at_cut'),
    'copy': ('target', 'entry', 'column', 'text'),
}


@dataclass(frozen=True)
class IntakeRequest:
    packet: dict
    round_id: str
    proof: str
    station: str
    op: str
    kind: str
    data: dict

    @classmethod
    def parse(cls, packet):
        fields(packet, ('version', 'round', 'proof', 'station', 'op', 'kind', 'data'))
        if type(packet['version']) is not int or packet['version'] != 1:
            raise Problem('unsupported_packet_version')
        round_id = identifier(packet['round'], 'round')
        proof = identifier(packet['proof'], 'proof')
        station = identifier(packet['station'], 'station')
        op = identifier(packet['op'], 'op')
        kind = packet['kind']
        if not isinstance(kind, str) or kind not in _DATA_FIELDS:
            raise Problem('unknown_operation_kind')
        data = fields(packet['data'], _DATA_FIELDS[kind])
        target = fields(data['target'], ('entry', 'birth'))
        identifier(target['entry'], 'entry')
        if target['birth'] is not None:
            if identifier(target['birth'], 'birth') == op:
                raise Problem('invalid_birth')
        identifier(data['column'], 'column')
        if kind == 'cut':
            nonempty_text(data['text_at_cut'], 'text_at_cut')
        else:
            nonempty_text(data['text'], 'text')
        if kind == 'copy':
            identifier(data['entry'], 'copy')
        if kind == 'edit' and data['layout_op'] is not None:
            identifier(data['layout_op'], 'layout_op')
        return cls(packet, round_id, proof, station, op, kind, data)


@dataclass(frozen=True)
class ProofGrant:
    round_id: str
    station: str
    fixed: dict


def _read_grant(db, proof):
    row = db.execute('SELECT round_id, station, fixed FROM proof_grants WHERE proof = ?', (proof,)).fetchone()
    return ProofGrant(row['round_id'], row['station'], decode(row['fixed'])) if row else None


def issue_proof_grant(db, round_id, raw, build_fixed):
    fields(raw, ('proof', 'station'))
    proof = identifier(raw['proof'], 'proof')
    station = identifier(raw['station'], 'station')
    grant = _read_grant(db, proof)
    if grant:
        if (grant.round_id, grant.station) != (round_id, station):
            raise Problem('proof_conflict', 409)
        return grant.fixed
    fixed = build_fixed()
    db.execute('INSERT INTO proof_grants VALUES (?, ?, ?, ?)', (proof, round_id, station, encode(fixed)))
    return fixed


def _birth_failure(parent, packet):
    target = packet['data']['target']['entry']
    if (parent.round_id != packet['round'] or parent.proof != packet['proof']
            or parent.request['kind'] != 'copy' or parent.request['data']['entry'] != target):
        return 'invalid_birth'
    if parent.result['status'] == 'rejected':
        return 'copy_rejected'
    if parent.result['status'] != 'accepted':
        return 'invalid_birth'
    return None


def _awaited_birth(db, request, grant):
    target = request.data['target']
    entry, birth = target['entry'], target['birth']
    in_opening = any(item['entry'] == entry for page in grant.fixed['pages']
                     for column in page['columns'] for item in column['entries'])
    position = read_position(db, request.round_id, entry)
    if birth is None:
        if not in_opening or position is None:
            raise Problem('unknown_formal_entry', entry=entry)
        return None
    if in_opening:
        raise Problem('invalid_birth')
    parent = read_receipt(db, birth)
    if parent is None:
        if position is not None:
            raise Problem('invalid_birth')
        if request.kind != 'edit':
            raise Problem('copy_not_received', dependency=birth)
        return birth
    failure = _birth_failure(parent, request.packet)
    if failure:
        raise Problem(failure, dependency=birth)
    if position is None:
        raise Problem('unknown_formal_entry', entry=entry)
    return None


def _receipt_fields(packet):
    return {key: packet[key] for key in ('round', 'proof', 'op', 'kind')}


def _close_invalid_dependents(db, parent):
    for dependant in list_copy_dependents(db, parent.op):
        failure = _birth_failure(parent, dependant.request)
        if failure:
            result = {**_receipt_fields(dependant.request), 'status': 'rejected',
                      'reason': failure, 'dependency': parent.op}
            finish_receipt(db, dependant.request, result)


def receive_operation(db, packet, is_sealed):
    request = IntakeRequest.parse(packet)
    prior = read_receipt(db, request.op)
    if prior:
        compare_request(prior, packet)
        if prior.result['status'] != 'pending':
            return prior.result
    layout = read_round(db, request.round_id)
    grant = _read_grant(db, request.proof)
    if grant is None:
        raise Problem('unknown_proof', 404)
    if (grant.round_id, grant.station) != (request.round_id, request.station):
        raise Problem('proof_conflict', 409)
    if is_sealed(request.round_id):
        raise Problem('round_sealed', 409)

    entry = request.data['target']['entry']
    pending_swap = swaps.find_pending_swap(db, request.round_id, request.proof, entry)
    if pending_swap is not None:
        # A handoff in flight: nothing is written; the same packet is simply retried later.
        raise Pending(swap=pending_swap)

    result = _receipt_fields(packet)
    data = request.data
    is_edit = request.kind == 'edit'
    if is_edit and swaps.is_stale_old_op(db, request.round_id, request.proof, entry, request.op):
        # Pre-swap edits that were never formally closed are refused once the swap lands.
        if prior is not None:
            discard_receipt(db, request.op)
        raise Problem('stale_swap_edit', 409, swap=swaps.find_handoff(db, request.round_id,
                                                                       request.proof, entry)['swap'])

    handoff = swaps.find_handoff(db, request.round_id, request.proof, entry)
    db.execute('SAVEPOINT intake_effect')
    try:
        dependency = _awaited_birth(db, request, grant)
        if dependency is None:
            if is_edit:
                outcome = accept_text_edit(db, request.round_id, entry, data['text'])
            elif request.kind == 'cut':
                outcome = asdict(accept_move(db, layout, entry, data['column']))
            else:
                outcome = asdict(accept_copy(db, layout, entry, data['entry'], data['column'],
                                             data['text'], request.op))
            result.update(status='accepted', **outcome)
    except Problem as error:
        db.execute('ROLLBACK TO intake_effect')
        dependency = None
        result.update(error.payload())
    finally:
        db.execute('RELEASE intake_effect')

    if handoff is not None:
        result['handoff'] = handoff
    if dependency is None:
        finish_receipt(db, packet, result)
    else:
        result.update(status='pending', dependency=dependency)
        save_pending_receipt(db, packet, result, dependency)
    _close_invalid_dependents(db, read_receipt(db, request.op))
    return result


def query_operation(db, op):
    receipt = read_receipt(db, op)
    if receipt is None:
        raise Problem('unknown_operation', 404)
    return receipt.result


def init_intake_schema(db):
    db.execute('''CREATE TABLE IF NOT EXISTS proof_grants (
        proof TEXT PRIMARY KEY,
        round_id TEXT NOT NULL REFERENCES layout_rounds(round_id),
        station TEXT NOT NULL,
        fixed TEXT NOT NULL
    )''')
    init_receipt_schema(db)

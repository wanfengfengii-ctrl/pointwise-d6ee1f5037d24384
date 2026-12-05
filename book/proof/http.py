import argparse
from dataclasses import asdict
from urllib.parse import urlsplit

from book.common import JsonHandler, LocalServer, Problem, fields, request_json, transaction
from book.proof.dispatch import init_dispatch_schema, read_operation
from book.proof.draft import read_draft
from book.proof.editing import copy_entry, cut_entry, edit_text
from book.proof.handoff import commit_swap, init_handoff_schema, prepare_swap
from book.proof.opening import init_opening_schema, open_proof, read_opening


_EDITORS = {'cut': cut_entry, 'copy': copy_entry, 'edit': edit_text}


def _proof_view(db, opening):
    columns = [column['column'] for page in opening.fixed['pages'] for column in page['columns']]
    column_order = {column: rank for rank, column in enumerate(columns)}
    draft = sorted(read_draft(db, opening.proof), key=lambda item: (column_order[item.column], item.rank))
    return {'proof': opening.proof, 'round': opening.round_id, 'station': opening.station,
            'fixed': opening.fixed, 'draft': [asdict(entry) for entry in draft]}


class ProofRequestHandler(JsonHandler):
    def _load_preview(self, round_id, proof, station):
        try:
            status, result = request_json(self.server.formal_url, f'/previews/{round_id}',
                                          'POST', {'proof': proof, 'station': station})
        except (OSError, ValueError) as error:
            raise Problem('formal_unavailable', 503) from error
        if status != 200:
            raise Problem(result['reason'], status, **result.get('details', {}))
        return result

    def route(self, method, path, body):
        with transaction(self.server.database, write=method == 'POST') as db:
            match method, path:
                case 'POST', ('proofs',):
                    return _proof_view(db, open_proof(db, body, self._load_preview))
                case 'GET', ('proofs', proof):
                    return _proof_view(db, read_opening(db, proof))
                case 'POST', ('operations',):
                    fields(body, ('kind',), ('proof', 'op', 'entry', 'column', 'copy', 'text'))
                    kind = body['kind']
                    if not isinstance(kind, str) or kind not in _EDITORS:
                        raise Problem('unknown_operation_kind')
                    return _EDITORS[kind](db, body).packet
                case 'GET', ('operations', op):
                    operation = read_operation(db, op)
                    if operation is None:
                        raise Problem('unknown_operation', 404)
                    return operation.packet
                case 'POST', ('swaps', 'prepare'):
                    return prepare_swap(db, body)
                case 'POST', ('swaps', 'commit'):
                    return commit_swap(db, body)
                case _:
                    raise Problem('unknown_route', 404)


def serve_proof(database, formal_url, port=0):
    base = urlsplit(formal_url)
    if (base.scheme != 'http' or base.hostname not in ('127.0.0.1', 'localhost')
            or base.username is not None or base.path not in ('', '/') or base.query or base.fragment):
        raise ValueError('formal URL must be a local HTTP origin')
    with transaction(database, write=True) as db:
        init_opening_schema(db)
        init_dispatch_schema(db)
        init_handoff_schema(db)
    return LocalServer(ProofRequestHandler, database, port, formal_url)


def main():
    parser = argparse.ArgumentParser(description='Local exhibition proof service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--formal-url', default='http://127.0.0.1:8765')
    parser.add_argument('--port', type=int, default=8766)
    args = parser.parse_args()
    with serve_proof(args.db, args.formal_url, args.port) as server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return


if __name__ == '__main__':
    main()

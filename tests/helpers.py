import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from book.common import request_json, running_server
from book.edition.http import serve_edition
from book.proof.http import serve_proof


_SAMPLE_PATH = Path(__file__).resolve().parents[1] / 'samples' / 'handout.json'


def by_column(preview):
    return {column['column']: column for page in preview['pages'] for column in page['columns']}


def labels(preview):
    return [(column['column'], entry['entry'], entry['text'])
            for page in preview['pages'] for column in page['columns'] for entry in column['entries']]


class BookTestCase(unittest.TestCase):
    def setUp(self):
        self.sample = json.loads(_SAMPLE_PATH.read_text(encoding='utf-8'))
        temporary = TemporaryDirectory(prefix='handout-tests-')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.formal = None
        self.proof = None
        self.formal_port = 0
        self.addCleanup(self.stop_formal)
        self.addCleanup(self.stop_proof)
        self.start_formal()
        self.start_proof()

    def start_formal(self):
        server = serve_edition(self.root / 'formal.sqlite', self.formal_port)
        self.formal = running_server(server)
        self.formal_url = self.formal.__enter__()
        self.formal_port = urlsplit(self.formal_url).port

    def stop_formal(self):
        if self.formal is not None:
            self.formal.__exit__(None, None, None)
            self.formal = None

    def start_proof(self):
        server = serve_proof(self.root / 'proof.sqlite', self.formal_url)
        self.proof = running_server(server)
        self.proof_url = self.proof.__enter__()

    def stop_proof(self):
        if self.proof is not None:
            self.proof.__exit__(None, None, None)
            self.proof = None

    def restart_formal(self):
        self.stop_formal()
        self.start_formal()

    def restart_proof(self):
        self.stop_proof()
        self.start_proof()

    def call(self, path, method='GET', body=None, *, local=False, status=200):
        base = self.proof_url if local else self.formal_url
        received, payload = request_json(base, path, method, body)
        self.assertEqual(received, status, (method, path, payload))
        return payload

    def prepare(self, round_id='R', proof='P'):
        self.call('/submissions', 'POST', self.sample['submission'])
        layout = {**self.sample['layout'], 'round': round_id}
        view = self.call('/rounds', 'POST', layout)
        if proof is not None:
            self.open_proof(round_id, proof)
        return view

    def open_proof(self, round_id='R', proof='P', station='desk', status=200):
        return self.call('/proofs', 'POST', {'round': round_id, 'proof': proof, 'station': station},
                         local=True, status=status)

    def operation(self, kind, op, entry, *, proof='P', status=200, **details):
        return self.call('/operations', 'POST', {'proof': proof, 'kind': kind, 'op': op,
                                                  'entry': entry, **details}, local=True, status=status)

    def receive(self, packet, status=200):
        return self.call('/intake', 'POST', packet, status=status)

    def preview(self, round_id='R'):
        return self.call(f'/previews/{round_id}')

    def receipt(self, op):
        return self.call(f'/receipts/{op}')

    def revise(self, changes=(), *, round_id='R', placements=(), status=200):
        return self.call(f'/rounds/{round_id}/columns', 'PATCH',
                         {'changes': list(changes), 'placements': list(placements)}, status=status)

    def seal(self, request='press', round_id='R', status=200):
        return self.call('/seals', 'POST', {'request': request, 'round': round_id}, status=status)

from tests.helpers import BookTestCase, by_column, labels


class BookLayoutTests(BookTestCase):
    def test_same_text_fits_as_two_entries(self):
        view = self.prepare(proof=None)
        frozen = self.call('/submissions/S')
        self.assertEqual([item['entry'] for item in frozen['entries']], ['X', 'Y', 'N'])
        self.assertEqual(view, self.preview())
        self.assertEqual(labels(view), [('east', 'X', '陶瓶'), ('east', 'Y', '陶瓶')])
        east = by_column(view)['east']
        self.assertEqual(east['used'], 2)
        self.assertEqual([entry['lines'] for entry in east['entries']], [1, 1])
        self.assertEqual([entry['source'] for entry in east['entries']], ['藏品登记 A-17', '藏品登记 B-24'])
        self.assertEqual(by_column(view)['west']['used'], 0)

    def test_overflow_keeps_preview(self):
        self.call('/submissions', 'POST', self.sample['submission'])
        initial = {**self.sample['layout'], 'placements': [{'entry': 'X', 'column': 'east'}]}
        before = self.call('/rounds', 'POST', initial)
        candidate = [{'entry': 'N', 'column': 'east'}]
        failure = self.revise(placements=candidate, status=422)
        self.assertEqual(failure['reason'], 'column_overflow')
        self.assertEqual(failure['details'], {'column': 'east', 'height': 2, 'used': 3})
        self.assertEqual(self.preview(), before)
        self.assertEqual(by_column(before)['east']['used'], 1)
        control = self.revise([{'column': 'east', 'width': 4, 'height': 3}], placements=candidate)
        east = by_column(control)['east']
        self.assertEqual(east['used'], 3)
        self.assertEqual([(item['entry'], item['lines']) for item in east['entries']], [('X', 1), ('N', 2)])

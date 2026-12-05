from tests.helpers import BookTestCase, by_column, labels


class LayoutRuleTests(BookTestCase):
    def test_atomic_freeze(self):
        first = self.call('/submissions', 'POST', self.sample['submission'])
        self.assertEqual(self.call('/submissions', 'POST', self.sample['submission']), first)
        new = {'entry': 'Z', 'text': '绢', 'source': '登记 Z'}
        missing = {'entry': 'Q', 'text': '铜'}
        failure = self.call('/submissions', 'POST', {'submission': 'missing', 'entries': [new, missing]}, status=422)
        self.assertEqual(failure['reason'], 'invalid_fields')
        self.assertEqual(self.call('/submissions/missing', status=404)['reason'], 'unknown_submission')
        duplicate = {'submission': 'duplicate', 'entries': [new, {**new, 'text': '石'}]}
        self.assertEqual(self.call('/submissions', 'POST', duplicate, status=422)['reason'], 'duplicate_entry')
        changed = {**self.sample['submission']['entries'][0], 'text': '旧号冲突'}
        conflict = {'submission': 'conflict', 'entries': [new, changed]}
        self.assertEqual(self.call('/submissions', 'POST', conflict, status=409)['reason'], 'revision_conflict')
        self.call('/originals/Z/v1', status=404)
        self.call('/submissions/conflict', status=404)
        source_conflict = {**self.sample['submission']['entries'][0], 'source': '其他出处'}
        self.assertEqual(self.call('/submissions', 'POST', {'submission': 'source-conflict',
                                                           'entries': [new, source_conflict]},
                                   status=409)['reason'], 'source_conflict')
        self.call('/originals/Z/v1', status=404)
        corrected = {'submission': 'conflict', 'entries': [{**new, 'text': '石'}]}
        self.assertEqual(self.call('/submissions', 'POST', corrected)['entries'][0]['text'], '石')
        clash = {**corrected, 'submission': 'S'}
        self.assertEqual(self.call('/submissions', 'POST', clash, status=409)['reason'], 'submission_conflict')
        self.assertEqual(self.call('/submissions/S'), first)
        self.assertEqual(labels(self.call('/rounds', 'POST', self.sample['layout'])),
                         [('east', 'X', '陶瓶'), ('east', 'Y', '陶瓶')])
        self.assertEqual(self.call('/originals/X/v1'), first['entries'][0])

    def test_line_rules(self):
        texts = {'A': 'A\u0301😀\n', 'B': '\r\n一\r\r二\n', 'C': '甲\r\n乙'}
        entries = [{'entry': key, 'text': value, 'source': f'登记 {key}'} for key, value in texts.items()]
        self.call('/submissions', 'POST', {'submission': 'unicode', 'entries': entries})
        layout = {
            'round': 'unicode', 'submission': 'unicode',
            'pages': [{'page': 'page', 'columns': [
                {'column': 'one', 'width': 2, 'height': 3},
                {'column': 'two', 'width': 2, 'height': 7},
            ]}],
            'placements': [{'entry': 'A', 'column': 'one'}, {'entry': 'C', 'column': 'two'},
                           {'entry': 'B', 'column': 'two'}],
        }
        view = self.call('/rounds', 'POST', layout)
        columns = by_column(view)
        self.assertEqual((columns['one']['used'], columns['two']['used']), (3, 7))
        self.assertEqual([entry['lines'] for entry in columns['two']['entries']], [2, 5])
        self.assertEqual({entry: text for _, entry, text in labels(view)}, texts)
        failure = self.revise([{'column': 'one', 'width': 2, 'height': 2}], round_id='unicode', status=422)
        self.assertEqual(failure['details'], {'used': 3, 'height': 2, 'column': 'one'})
        invalid = self.revise([{'column': 'one', 'width': True, 'height': 3}], round_id='unicode', status=422)
        self.assertEqual(invalid['reason'], 'invalid_dimension')
        self.assertEqual(self.preview('unicode'), view)

    def test_resize_rollback(self):
        initial = self.prepare(proof=None)
        failed = self.revise([{'column': 'west', 'remove': True},
                              {'column': 'east', 'width': 1, 'height': 2}], status=422)
        self.assertEqual(failed['reason'], 'column_overflow')
        self.assertEqual(failed['details']['used'], 4)
        self.assertEqual(self.preview(), initial)
        resized = self.revise([{'column': 'east', 'width': 1, 'height': 4}])
        self.assertEqual(by_column(resized)['east']['used'], 4)
        self.assertEqual(labels(resized), labels(initial))

    def test_remove_occupied(self):
        initial = self.prepare(proof=None)
        failure = self.revise([{'column': 'east', 'remove': True}], status=422)
        self.assertEqual(failure['reason'], 'occupied_column')
        self.assertEqual(self.preview(), initial)
        after = self.revise([{'column': 'west', 'remove': True}])
        self.assertEqual(list(by_column(after)), ['east'])
        self.assertEqual(labels(after), labels(initial))

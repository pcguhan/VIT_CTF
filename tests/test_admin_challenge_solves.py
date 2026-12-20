import re
import unittest

from models import db
from models.challenge import Challenge
from models.submission import Solve
from tests.ui_fixture import app, seed


class AdminChallengeSolveCounts(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()
        with self.client.session_transaction() as session:
            session['_user_id'] = '1:fixture-admin'
            from tests.ui_fixture import register_test_session
            register_test_session(session)
            session['_fresh'] = True

    def test_solves_column_counts_participants_only(self):
        with app.app_context():
            challenge = Challenge.query.order_by(Challenge.id).first()
            challenge_id, name = challenge.id, challenge.name
            Solve.query.filter_by(challenge_id=challenge_id).delete()
            db.session.add_all([Solve(user_id=2, challenge_id=challenge_id, points_earned=100),
                                Solve(user_id=1, challenge_id=challenge_id, points_earned=100)])
            db.session.commit()
        html = self.client.get('/admin/labs').get_data(as_text=True)
        row = html[html.index(name):]
        row = row[:row.index('</tr>')]
        cells = re.findall(r'<td>([^<]*)</td>', row)
        self.assertIn('1', [cell.strip() for cell in cells])


if __name__ == '__main__':
    unittest.main()

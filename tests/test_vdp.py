import unittest
from unittest.mock import patch

from tests.ui_fixture import app, seed


class VulnerabilityDisclosureTests(unittest.TestCase):
    def setUp(self):
        seed()
        self.client = app.test_client()

    def test_policy_is_public_and_sections_are_in_order(self):
        response = self.client.get('/vdp')
        self.assertEqual(response.status_code, 200)
        text = response.text
        headings = ['Purpose', 'Scope', 'Out of scope', 'Rules of engagement',
                    'Where to report', 'What to include', 'Our commitments',
                    'Safe harbour', 'Recognition']
        positions = [text.index('>' + heading + '</h2>') for heading in headings]
        self.assertEqual(positions, sorted(positions))
        self.assertIn('mailto:hodcc.byb@vit.ac.in', text)
        self.assertIn('class="ca-vdp-nav"', text)
        self.assertNotIn('class="ca-brand__mark"', text)
        self.assertIn('class="ca-brand__word"', text)
        self.assertIn('within 3 business days', text)
        self.assertIn('within 14 days', text)
        self.assertIn('within 90 days', text)
        self.assertGreater(text.index('Last updated:'), positions[-1])
        self.assertIn('/static/css/cyberarena.css', text)
        self.assertIn('/static/css/vdp.css', text)

    def test_scope_uses_configured_domain_without_listing_localhost(self):
        with patch.dict(app.config, PUBLIC_DOMAIN='arena.example.edu'):
            self.assertIn('<strong>arena.example.edu</strong>', self.client.get('/vdp').text)
        with patch.dict(app.config, PUBLIC_DOMAIN='localhost'):
            scope = self.client.get('/vdp').text.split('id="vdp-scope"')[1].split('</section>')[0]
            self.assertIn('CyberArena production website', scope)
            self.assertNotIn('localhost', scope)

    def test_policy_and_home_link_work_without_react_build(self):
        with patch.dict(app.config, SERVE_ARENA=False):
            self.assertEqual(self.client.get('/vdp').status_code, 200)
            self.assertIn('href="/vdp"', self.client.get('/').text)

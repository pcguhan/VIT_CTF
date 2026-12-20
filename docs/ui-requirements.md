# Local UI verification

Install `requirements-dev.txt` and build the React app with `npm --prefix frontend ci` and `npm --prefix frontend run build`.

Run the browser fixture on loopback:

```powershell
.\.venv\Scripts\python.exe scripts/preview_ui.py --arena
```

The fixture uses SQLite and fake Redis with disposable data. It exposes `/_preview/as/preview-player` and `/_preview/as/preview-admin` only in this preview process. Use a separate browser context for each role. Restart the preview to reset it.

With Microsoft Edge installed, run the participant and admin browser smoke tests:

```powershell
.\.venv\Scripts\python.exe tests/browser_arena.py
```

Run the Flask route, access control, scoring, and query-count tests with `python -m unittest discover -v`. The Google callback tests mock Google's verified claims. Complete a browser login with a real VIT Workspace account to validate a configured deployment.

For the retained server-rendered fallbacks, start `scripts/preview_ui.py` without `--arena`, then run `tests/browser_ui.py` followed by `tests/browser_competition.py`.

For the interactive field-station redesign, start the built frontend fixture on
port 5054 (`python scripts/preview_ui.py --arena --port 5054`) and run
`python artifacts/verify_field_station.py`. It checks the reduced-motion homepage,
guide, catalog sorting/search, recommendations, leaderboard visibility and admin
shortcuts at 1440/768/390/320px in both modes. Catalog and standings responses use
clearly isolated browser fixtures. Screenshots are written to `artifacts/ui/`.

For the animated public homepage, build the frontend and run Vite preview on
127.0.0.1:5053. `python artifacts/verify_signal_home.py` supplies a mocked public
session and checks responsive text fit, canvas/text animation, pause/resume,
reduced motion, palette switching and guide links. It does not require the backend.

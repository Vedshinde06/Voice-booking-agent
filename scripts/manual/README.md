# Manual check scripts

Old ad hoc scripts used while building the agent. They are not part of the test suite: pytest collects only from `tests/` and `voice/tests/`.

Most of them call a backend running on `http://localhost:8000`. Some import `app` directly. `test_db.py` connects to the local dev database, not the test database.

Run one from the repo root as a module, so `app` can be imported:

```powershell
.\.venv\Scripts\python -m scripts.manual.test_basic
```

- `requests/`: JSON request bodies for `POST /agent/chat`, for use with curl or a REST client
- `output/`: saved output from earlier runs

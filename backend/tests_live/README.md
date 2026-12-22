# Live provider tests

These tests call **real external services** (some of them paid). They are not part of `pytest`'s default run
(`testpaths = ["tests"]`), they are not run by the ordinary CI workflows, and they skip themselves unless **both**:

1. `RESOLVEAI_LIVE_TESTS=1` is set (an explicit decision to spend money and send traffic), and
2. the credentials for that particular provider are present in the environment.

```bash
cd backend
export RESOLVEAI_LIVE_TESTS=1
export ANTHROPIC_API_KEY=... ANTHROPIC_MODEL=...      # only the providers you want to test
pytest tests_live -v -rs                              # -rs prints why each skipped test skipped
pytest tests_live -k claude                           # one provider
```

What each file checks and what it deliberately does not: see `docs/INTEGRATION_GUIDE.md` ("Live provider tests").
Every test keeps requests tiny (one short prompt, one small image, a handful of vectors). Nothing here is a load test.
No test prints a credential, and none writes to a collection, mailbox or account other than the throwaway ones it creates
or the single address you name in `LIVE_TEST_EMAIL_TO`.

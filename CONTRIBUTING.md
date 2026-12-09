# Contributing

NexDL is stdlib-only at runtime. Keep it that way: no third-party imports in
`nexdl/`, and no bundled site secrets, tokens or crypto keys.

## Adding an extractor

1. Subclass `InfoExtractor` in `nexdl/extractors/` and implement `_extract()`.
2. Set `IE_NAME` and a `_VALID_URL` regex with a named `id` group where possible.
3. Build `Format` entries with `self._format()` and return `self._build_info()`.
4. Register the class in `nexdl/extractors/__init__.py` **before** `GenericIE`,
   or ship it as a plugin under the `nexdl.extractors` entry-point group.
5. Add an offline test with `tests/fakes.py::FakeHttpClient` — no network calls.

See `examples/plugin.py` for a minimal external extractor. For simple sites,
prefer a declarative JSON rule: copy
`nexdl/extractors/rules/_template.json` to `my-site.json` and fill in public
endpoints and dotted JSON paths — no Python class needed. Complex sites still
get a dedicated extractor class.

## Tests and checks

```bash
python3 -m unittest discover -s tests -v
python3 -m pip wheel . --no-deps
# optional, requires network:
NEXDL_LIVE_TESTS=1 python3 -m unittest tests.test_live_smoke -v
```

CI runs the offline suite on Python 3.10–3.13. Ruff checks `E`, `F`, `B`, `UP`,
`SIM` and `I` (with documented ignores in `pyproject.toml`); MyPy is a blocking
step. Do not claim a check passed unless you ran it locally.

## Style

- Match the surrounding code; prefer small, targeted diffs.
- Do not delete unrelated code or reformat whole files.
- Update `README.md`, `ARCHITECTURE.md` and `CHANGELOG.md` when behaviour changes.

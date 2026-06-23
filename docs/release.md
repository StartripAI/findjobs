# Release Process

## Version Source

`pyproject.toml` is the source of truth for the package version. Runtime
`findjobs.__version__` reads installed package metadata and falls back to the
same source version during local development.

## Local Gate

Run before tagging:

```bash
ruff check .
mypy findjobs
pytest -q
python -m build
twine check dist/*
check-wheel-contents dist/*.whl
python -m pip install --force-reinstall --no-deps dist/*.whl
findjobs version
```

## Release Checklist

- Update `CHANGELOG.md`.
- Confirm `config.example.yaml` and `findjobs/templates.py` describe the same safe defaults.
- Confirm `findjobs doctor --privacy` passes or explains warnings.
- Confirm no private tracker DB, browser profile, resume, or API key is included in the package.
- Prefer PyPI Trusted Publishing and provenance/attestation when publishing from GitHub Actions.

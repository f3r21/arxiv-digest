# 0002. Fold Translator Into `digest` With SQLite Cache and Provider Seam

The standalone `translator` FastAPI microservice was folded into `digest/translation.py` as an in-process module with a `TranslationProvider` protocol (`MyMemoryProvider`, `NoopProvider`) and a persistent SQLite WAL cache (`data/translation_cache.db`) that never stores fallback/failed translations.

## Considered Options

- **Keep `translator` as a separate container**: Consumed a 120 MB memory limit (60 MB reservation) on a 1 GB VM for a single daily caller, cached failed English fallbacks in RAM forever, and had mismatched client/server HTTP timeouts (5 s vs 10 s per chunk).
- **In-process module in `digest` (chosen)**: Removes one container (reducing production memory limits from 570 MB to 450 MB), deduplicates translations once per run under a global monotonic deadline, and isolates the translation backend behind `TranslationProvider`.

## Consequences

- Production runs 4 containers (`caddy`, `subscriptions`, `digest`, `listener`); development adds `mailhog` (5 containers).
- Changing translation providers in the future only requires adding a new `TranslationProvider` adapter in `digest/translation.py`.

# The Daily Abstract

Daily arXiv research digest delivered by email in Spanish, with web-managed subscriptions, public SEO editions, and reply-by-email PDF link requests.

## Language

**Subscriber**:
A person with a confirmed email address, selected **Category** list, optional **Keywords**, and daily paper cap stored in `subscribers.db`.
_Avoid_: User, reader, member, account

**Pending Confirmation**:
An unverified signup request waiting for double opt-in via a time-limited token before becoming a **Subscriber**.
_Avoid_: Unverified user, draft subscription

**Suppression**:
A permanent block on future confirmation emails for a hashed address created when someone clicks "this wasn't me".
_Avoid_: Blocklist entry, opt-out, blacklist

**Category**:
An arXiv subject classification code (such as `cs.AI` or `stat.ML`) from the validated catalog.
_Avoid_: Topic, tag, feed, channel

**Keywords**:
Case-insensitive terms configured by a **Subscriber** to filter papers by title or abstract when present.
_Avoid_: Tags, queries, filters

**Digest**:
The daily personalized email sent to a **Subscriber** containing their matched papers, links, and management URLs.
_Avoid_: Newsletter, bulletin, report

**Issue**:
A numbered daily run of the digest pipeline (`digest_issues.id`) shared across all deliveries and **Edition** files generated that day.
_Avoid_: Run, batch, job

**Snapshot**:
The ordered list of papers last emailed to a **Subscriber** (`subscriber_last_digest`), used to resolve numbered **Reply** requests.
_Avoid_: Cache, history, last email

**Reply**:
An inbound email from a **Subscriber** containing paper numbers from their latest **Snapshot** to request arXiv abstract and PDF links.
_Avoid_: Response, command, request

**Archive**:
The public collection of unfiltered daily papers written as JSON by `digest` and served read-only by `subscriptions` at `/archive`.
_Avoid_: History, backup, index

**Edition**:
A single `(category, date)` JSON file in the **Archive** grouping papers by their primary arXiv **Category** on a UTC date.
_Avoid_: Issue, snapshot, page

**Translation Cache**:
The persistent SQLite store (`translation_cache.db`) of successful EN→ES title and abstract translations keyed by content hash.
_Avoid_: Dictionary, memory cache

"""C17 The web layer: every service function at a web address (Spec 5, C17; Spec 3, Service layer).

What: a FastAPI app that publishes each contract function of core/<module>/service.py
as POST /api/v1/<module>/<function> (and GET for simple get_, list_ and find_ calls),
serves thumbnails and images under a cache-for-ever address (/img/...), and refuses
anything that does not come from the app itself (Stack decisions SD-15).
Why: the screens are web pages and cannot call Python; the same addresses serve the
desktop, a browser and later a server, built and tested once.
Outcome: `python -m api --db <path>` runs the engine behind these addresses;
`python -m api.typescript` writes the TypeScript types the screens use.

Rule: this package imports only core.<module>.service, core.contracts and
core.shared.runtime (tests/architecture enforces it). It never touches the database.
"""

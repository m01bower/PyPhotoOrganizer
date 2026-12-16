# Contract changes

The schema (`core/db/schema.sql`), the shared shapes and errors (`core/contracts/`), the
shared parts (`core/shared/`) and every `core/<module>/service.py` signature are **frozen**
once the operator approves phase 1. A builder who needs one changed does not change it:
they add an entry here and keep building against the current contract or their stand-in.

The architect decides each entry. An approved change is made by the architect in one
commit that updates the contract, the stand-in and the contract tests together, and
names the entry.

## How to ask

Copy this block to the end of the file:

```
### CC-nnn · <short title>
- Asked by: <module>, <date>
- Change: <the exact signature, shape, column, error code or job type>
- Why: <what cannot be built without it>
- Who calls it / who is affected: <modules and screens>
- Status: asked | approved | refused (reason) | done (commit)
```

## Entries

None yet.

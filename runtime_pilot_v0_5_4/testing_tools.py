"""Shared by the tests. Not part of the runtime."""

# Lets a test turn a current ledger back into an older one. A real older ledger has none of these.
UNLOCK_VERSION = """
    DROP TRIGGER no_older_version_insert;
    DROP TRIGGER no_older_version_update;
    DROP TRIGGER version_is_not_removed;
"""


def use_up_family_credits(rt, root="parent"):
    """Since v0.5.4 a family's own credits pay before the commons does. Tests about the
    commons, arrears and reviews start from a family that has spent them."""
    with rt.transaction() as db:
        db.execute("UPDATE budgets SET available=0 WHERE root=?", (root,))

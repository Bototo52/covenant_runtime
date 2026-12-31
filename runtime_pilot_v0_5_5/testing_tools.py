"""Shared by the tests. Not part of the runtime."""


def unlock(db):
    """Remove the ledger's own rules, so that a test can turn a current ledger back into an
    older one or set up a state the runtime itself never allows."""
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
        db.execute(f"DROP TRIGGER {name}")


def use_up_family_credits(rt, root="parent"):
    """Since v0.5.4 a family's own credits pay before the commons does. Tests about the
    commons, arrears and reviews start from a family that has spent them."""
    with rt.transaction() as db:
        db.execute("UPDATE budgets SET available=0 WHERE root=?", (root,))

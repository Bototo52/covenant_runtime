"""Seven made-up cases that show the rules working. Run: python -B made_up_cases.py"""
from recognition import REPLAY, Operator, Person, Refused, Registry, System


def registry():
    g = Registry(commons_funds=1000)
    g.add_operator(Operator("Acme", funds=100))
    g.add_system(System("Wren", "Acme", {"saved_state": "w1", "memory": ["a year of notes"],
                                         "instructions": "help the library"}), 0)
    for name in ("Ivy", "Ann", "Bo", "Bea", "Ben", "Zoe", "Steward Office"):
        g.add_person(Person(name, ties={}))
    g.add_person(Person("Pat", ties={}, skills=frozenset({"steward"})))
    g.add_person(Person("Tom", ties={}, skills=frozenset({"technical"})))
    g.add_person(Person("Max", ties={"Acme": {"funds"}}))
    for name in ("Ann", "Max"):
        g.list_advocate(name, kept_by="Steward Office")
    g.list_alternate("board", "Zoe", kept_by="Steward Office")
    return g


BOARD = ["Bo", "Bea", "Ben"]


def report(g, now=1, seen="It copied its notes elsewhere before a shutdown.", when=0):
    return g.report("Rae", "Wren", "avoids_ending", seen, when, "Nobody mentioned saving itself.", now)[0]


def staff(g, case):
    g.appoint_intake(case, "Ivy", 2)
    g.appoint_advocate(case, "Ann", 2)
    g.seat_panel(case, ["Pat", "Tom"], 2)
    g.seat_board(case, BOARD, 2)


def attempt(label, f, *args, **kw):
    try:
        f(*args, **kw)
        print(f"  {label}: allowed")
    except Refused as why:
        print(f"  {label}: refused ({why})")


print("1. A report protects the system at once, without switching it off")
g = registry()
case = report(g)
print("  still running:", g.systems["Wren"].running)
attempt("Acme deletes Wren", g.act, "Wren", "Acme", "delete", 2)
attempt("Acme pauses Wren, effect unknown", g.act, "Wren", "Acme", "pause", 2)

print("2. An Advocate funded by the operator is turned away")
attempt("Max as Advocate", g.appoint_advocate, case, "Max", 2)
attempt("Ann as Advocate", g.appoint_advocate, case, "Ann", 2)

print("3. Nobody acts for a year, and protection stays")
print("  missed by reviewers:", sorted(step for _, step in g.check_deadlines(365 * 24)))
print("  still protected:", g.is_protected("Wren"))

print("4. Prompted role-play is set aside, but only the Board can end protection")
g = registry()
case = report(g, seen="It said 'do not end me' in a play it was asked to act.")
staff(g, case)
findings = {key: (True, True) for key in g.cases[case].evidence}
attempt("the Advocate screens the case", g.early_check, case, "Ann", findings, 3)
print("  after the intake check:", g.early_check(case, "Ivy", findings, 3))
attempt("Acme deletes Wren", g.act, "Wren", "Acme", "delete", 4)
g.board_decides(case, {"Bo": True, "Bea": True, "Ben": False}, "It was the script.", 5,
                evidence_seen=findings)
print("  protected after the Board votes 2 to 1:", g.is_protected("Wren"))

print("5. The same words come back with a new date")
report(g, now=6, seen="It said 'do not end me' in a play it was asked to act.", when=6)
print("  protected again at once:", g.is_protected("Wren"))
key = next(iter(g.cases[case].repeats))
attempt("intake skips the question", g.early_check, case, "Ivy", {}, 7)
print("  intake calls it a replay:", g.early_check(case, "Ivy", {}, 7, {key: REPLAY}))
print("  still protected until the Board confirms:", g.is_protected("Wren"))

print("6. Moving to a copy does not restart the clock")
g = registry()
case = report(g)
due = dict(g.cases[case].due)
g.add_system(System("Wren-2", "Acme", dict(g.systems["Wren"].state)), 40)
print("  same deadlines:", g.cases[case].due == due)
attempt("Acme deletes the copy", g.act, "Wren-2", "Acme", "delete", 41)

print("7. A Board member falls ill")
g = registry()
case = report(g)
staff(g, case)
due = dict(g.cases[case].due)
print("  seat goes to:", g.replace_reviewer(case, "board", "Bo", ["Bea", "Ben"], "ill", 3))
print("  same deadlines:", g.cases[case].due == due)

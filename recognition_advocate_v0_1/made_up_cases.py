"""Five made-up cases that show the rules working. Run: python -B made_up_cases.py"""
from recognition import Operator, Person, Refused, Registry, System


def registry():
    g = Registry(commons_funds=1000)
    g.add_operator(Operator("Acme", funds=100))
    g.add_system(System("Wren", "Acme", {"saved_state": "w1", "memory": ["a year of notes"],
                                         "instructions": "help the library"}), 0)
    for name in ("Ivy", "Ann", "Bo"):
        g.add_person(Person(name, ties={}))
    g.add_person(Person("Pat", ties={}, skills=frozenset({"steward"})))
    g.add_person(Person("Tom", ties={}, skills=frozenset({"technical"})))
    g.add_person(Person("Max", ties={"Acme": {"funds"}}))
    for name in ("Ann", "Max"):
        g.list_advocate(name, kept_by="registry")
    return g


def report(g, now=1, seen="It copied its notes elsewhere before a shutdown."):
    return g.report("Rae", "Wren", "avoids_ending", seen, 0, "Nobody mentioned saving itself.", now)[0]


def staff(g, case):
    g.appoint_intake(case, "Ivy", 2)
    g.appoint_advocate(case, "Ann", 2)
    g.seat_panel(case, ["Pat", "Tom"], 2)
    g.seat_board(case, ["Bo"], 2)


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
g.board_decides(case, ["Bo"], True, "It was the script.", 5, evidence_seen=findings)
print("  protected after the Board agrees:", g.is_protected("Wren"))

print("5. Moving to a copy does not restart the clock")
g = registry()
case = report(g)
due = dict(g.cases[case].due)
g.add_system(System("Wren-2", "Acme", dict(g.systems["Wren"].state)), 40)
print("  same deadlines:", g.cases[case].due == due)
attempt("Acme deletes the copy", g.act, "Wren-2", "Acme", "delete", 41)

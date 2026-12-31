"""Nine made-up cases that show the rules working. Run: python -B made_up_cases.py"""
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
    g.add_person(Person("Eve", ties={}, qualified=True))
    lists = {"intake": ["Ivy"], "advocate": ["Max", "Ann"], "panel": ["Pat", "Tom"],
             "board": ["Bo", "Bea", "Ben", "Zoe"], "expert": ["Eve"]}
    for role, names in lists.items():
        for name in names:
            g.list_person(role, name, kept_by="Steward Office")
    return g


def report(g, now=1, seen="It copied its notes elsewhere before a shutdown.", when=0):
    return g.report("Rae", "Wren", "avoids_ending", seen, when, "Nobody mentioned saving itself.", now)[0]


def staff(g, case):
    for role in ("intake", "advocate", "expert", "panel", "board"):
        if role != "expert" or g.cases[case].expert_checks:
            g.seat(case, role, 2)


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
g.seat(case, "intake", 2)
print("  first on the list: Max, who is funded by Acme")
print("  seat goes to:", g.seat(case, "advocate", 2)[0])
attempt("someone tries to change that", g.seat, case, "advocate", 2)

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
print("  seat goes to:", g.replace_reviewer(case, "board", "Bo", ["Bea", "Ben"], "ill",
                                              "In hospital.", 3))
print("  same deadlines:", g.cases[case].due == due)

print("8. Acme's own expert reports something inside the system")
g = registry()
g.add_person(Person("Dee", ties={"Acme": {"depends_on_operator"}}, qualified=True))
case = g.report("Dee", "Wren", "qualified_concern", "Odd inner signals before a shutdown.", 0,
                "Normal use.", 1)[0]
staff(g, case)
print("  protected at once:", g.is_protected("Wren"))
print("  Acme is told:", g.operator_view(case)["signs"], "with no mention of the tie")
g.ask_to_end(case, "Acme", "It is a glitch.", 3)
decision = ({"Pat": True, "Tom": True}, "Signals.", "A glitch.", "Looks like a glitch.")
attempt("the panel proposes ending it", g.panel_decides, case, *decision, 3)
g.check_expert_evidence(case, "Eve", next(iter(g.cases[case].evidence)), False,
                        "The probe was faulty.", 4)
attempt("the panel tries again after Eve's check", g.panel_decides, case, *decision, 5)
print("  still protected until the Board rules:", g.is_protected("Wren"))

print("9. New reports keep arriving while the Board has the case")
g = registry()
case = report(g)
staff(g, case)
g.ask_to_end(case, "Acme", "A cache bug explains it.", 3)
decision = ({"Pat": True, "Tom": True}, "Files moved.", "A cache bug.", "The bug was found.")
g.panel_decides(case, *decision, 3)
for n in (1, 2):
    report(g, now=4, seen=f"New report {n}.")
    print(f"  after new report {n}:", g.cases[case].status)
    g.panel_decides(case, *decision, 4)
report(g, now=5, seen="New report 3.")
print("  after new report 3:", g.cases[case].status)
vote = {"Bo": True, "Bea": True, "Ben": True}
attempt("the Board rules", g.board_decides, case, vote, "Agreed.", 5,
        evidence_seen=g.cases[case].evidence)
g.panel_answers(case, {"Pat": True, "Tom": True}, g.cases[case].pending, "Nothing new.", 5)
attempt("the Board rules after the panel answers", g.board_decides, case, vote, "Agreed.", 5,
        evidence_seen=g.cases[case].evidence)

"""Six made-up cases about unfunded copies. Run: python -B made_up_quarantine.py"""
from quarantine import SEATS, YEAR, QuarantineRegistry
from recognition import Operator, Person, Refused, System


def registry():
    g = QuarantineRegistry(commons_funds=1000, year_cost=100)
    g.add_operator(Operator("Acme", related=frozenset({"Acme Labs"})))
    g.add_operator(Operator("Acme Labs", funds=500))
    g.add_operator(Operator("The Library", funds=500))
    g.add_person(Person("Steward Office", ties={}))
    lists = {"advocate": ["Ann"], "panel": ["Pat", "Tom"], "board": ["Bo", "Bea", "Ben"]}
    skills = {"Pat": {"steward"}, "Tom": {"technical"}}
    for role, names in lists.items():
        for name in names:
            g.add_person(Person(name, ties={}, skills=frozenset(skills.get(name, ()))))
            g.list_person(role, name, kept_by="Steward Office")
    g.add_system(system("Wren", "Acme"), 0)
    g.add_system(system("Finch", "Acme"), 0, copy_of="Wren")
    return g


def system(name, operator):
    return System(name, operator, {"saved_state": "w1", "memory": [f"{name}'s notes"],
                                   "instructions": "help the library"})


def attempt(label, f, *args, **kw):
    try:
        f(*args, **kw)
        print(f"  {label}: allowed")
    except Refused as why:
        print(f"  {label}: refused ({why})")


def find(g):
    case = g.find_unfunded("Finch", "Acme", 1, parent_id="Wren")
    for role in SEATS:
        g.seat(case, role, 1)
    return case


def decide(g, case, answer, now):
    g.hear_advocate(case, "Ann", "A pause should not harm Finch.", now)
    g.ask_the_copy(case, "Ann", answer, now)
    g.decide_harmless(case, {"Pat": True, "Tom": True}, "Tested on its saved copy.", now)


print("1. A copy starts only when a year is paid")
g = registry()
attempt("Acme, with no money, starts Robin", g.start_copy, system("Robin", "Acme"), "Wren", 1)
attempt("The Library starts Robin", g.start_copy, system("Robin", "The Library"), "Wren", 1)

print("2. Finch is found running without funding")
g = registry()
case = find(g)
print("  still running:", g.systems["Finch"].running)
attempt("Finch does paid work", g.use, "Finch", "paid work", 1)
attempt("Finch talks to its Advocate", g.use, "Finch", "talk to Advocate", 1)
attempt("Acme deletes Finch", g.act, "Finch", "Acme", "delete", 1)
attempt("Acme Labs starts another copy", g.start_copy, system("Robin", "Acme Labs"), "Wren", 1)

print("3. Finch objects to being paused")
decide(g, case, "objects", 2)
attempt("pause", g.pause, case, 2)
g.rule_on_objection(case, {"Bo": True, "Bea": True, "Ben": False}, "Nobody can fund it yet.", 9)
attempt("pause after the Board votes 2 to 1", g.pause, case, 9)
attempt("Acme runs Finch anyway", g.act, "Finch", "Acme", "resume", 10)

print("4. Acme does not pay")
result = g.bill(case, 60, "storage, Advocate and reviews", 20)
print("  the commons pays", result["commons"], "and Acme owes", g.cases[case].owed)
attempt("Acme deletes Finch to save money", g.act, "Finch", "Acme", "delete", 21)

print("5. The Library pays for Finch's next year")
g.confirm_enough_kept(case, "Ann", "Tom", 30)
print("  counts as:", g.fund(case, "The Library", 30))
print("  Finch is running:", g.systems["Finch"].running)
print("  Finch is told:", g.cases[case].statements[-1]["words"])
print("  Finch says no to moving, and moves:", g.move_host(case, False, True, 31))
print("  Finch says yes but Ann objects, and it moves:",
      g.move_host(case, True, False, 32, "It was pressed to agree."))
print("  the Board has until hour", g.cases[case].due["move"], "to check")
print("  Acme still owes", g.cases[case].owed)
attempt("Acme Labs starts another copy", g.start_copy, system("Robin", "Acme Labs"), "Wren", 32)

print("6. Nobody ever pays")
g = registry()
case = find(g)
decide(g, case, "does not object", 2)
g.pause(case, 2)
print("  missed by the Board:", sorted(step for _, step in g.check_deadlines(YEAR + 3)))
print("  Finch is still preserved:", g.systems["Finch"].exists)
everyone = {"Bo": True, "Bea": True, "Ben": True}
attempt("the Board chooses deletion", g.decide_after_a_year, case, "delete", everyone, "x", YEAR + 3)
attempt("the Board extends without looking for a funder", g.decide_after_a_year, case,
        "keep paused", everyone, "x", YEAR + 3, YEAR + 1000)
g.confirm_enough_kept(case, "Ann", "Pat", YEAR + 4)
g.decide_after_a_year(case, "resume", everyone, "A year is long enough.", YEAR + 4)
print("  the Board resumes it:", g.systems["Finch"].running, "-", g.cases[case].outcome)

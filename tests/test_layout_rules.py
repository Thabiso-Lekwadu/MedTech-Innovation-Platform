"""Layout rules Streamlit enforces at render time, checked before it runs.

Streamlit refuses to nest an expander inside an expander, and it refuses by
raising, which takes the whole page down. There is no warning and no degraded
rendering: the tab is a traceback.

That is a nasty failure mode for this project specifically, because the offence
and the crash are in different places. `product_facts` opened an expander to
explain why a vaccine has no single spoiling temperature. It was called from
inside the register-an-appliance expander. Nothing about either piece of code
looks wrong on its own, and the page only died when somebody opened that form.

The harness stub now enforces the same rule, so any path it executes is
covered. This file covers the paths it does not: it reads the source, follows
calls into the module's own functions, and fails on a helper that opens an
expander while an expander is already open.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DASHBOARD = ROOT / "app" / "dashboard.py"


def _is_expander(node) -> bool:
    return (isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "expander")


def _nesting_violations(source: str) -> list[str]:
    tree = ast.parse(source)
    functions = {n.name: n for n in tree.body
                 if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}

    resolved: dict[str, tuple[str, int] | None] = {}

    def opens_an_expander(name: str, seen=()) -> tuple[str, int] | None:
        """Where `name` ends up opening an expander, directly or through a call
        to another function in this module. Recursion is bounded by `seen`."""
        if name in resolved:
            return resolved[name]
        if name in seen:
            return None
        node = functions[name]
        for inner in ast.walk(node):
            if _is_expander(inner):
                resolved[name] = (name, inner.lineno)
                return resolved[name]
        for inner in ast.walk(node):
            if (isinstance(inner, ast.Call) and isinstance(inner.func, ast.Name)
                    and inner.func.id in functions):
                found = opens_an_expander(inner.func.id, seen + (name,))
                if found:
                    resolved[name] = found
                    return found
        resolved[name] = None
        return None

    problems: list[str] = []

    class Walker(ast.NodeVisitor):
        def __init__(self):
            self.open_at: list[int] = []

        def visit_With(self, node):
            opened = [i for i in node.items if _is_expander(i.context_expr)]
            if opened and self.open_at:
                problems.append(
                    "line %d opens an expander inside the one opened at line %d"
                    % (node.lineno, self.open_at[-1]))
            if opened:
                self.open_at.append(node.lineno)
            for statement in node.body:
                self.visit(statement)
            if opened:
                self.open_at.pop()

        def generic_visit(self, node):
            if (self.open_at and isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Name)
                    and node.func.id in functions):
                found = opens_an_expander(node.func.id)
                if found:
                    problems.append(
                        "line %d calls %s() inside the expander opened at line "
                        "%d, and %s() opens an expander at line %d"
                        % (node.lineno, node.func.id, self.open_at[-1],
                           found[0], found[1]))
            ast.NodeVisitor.generic_visit(self, node)

    for node in list(functions.values()) + [
            n for n in tree.body
            if not isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]:
        Walker().visit(node)

    return sorted(set(problems))


def test_the_dashboard_never_nests_an_expander():
    violations = _nesting_violations(DASHBOARD.read_text(encoding="utf-8"))
    assert not violations, (
        "Streamlit raises on a nested expander and the tab becomes a "
        "traceback:\n  " + "\n  ".join(violations))


def test_the_check_catches_a_direct_nesting():
    """A test for the test. A checker that cannot fail proves nothing."""
    source = (
        "import streamlit as st\n"
        "with st.expander('outer'):\n"
        "    with st.expander('inner'):\n"
        "        st.write('x')\n")
    assert _nesting_violations(source)


def test_the_check_catches_nesting_through_a_helper():
    """The shape that actually happened: neither piece looks wrong alone."""
    source = (
        "import streamlit as st\n"
        "def facts():\n"
        "    with st.expander('why'):\n"
        "        st.write('x')\n"
        "with st.expander('register'):\n"
        "    facts()\n")
    assert _nesting_violations(source)


def test_the_check_catches_nesting_two_calls_deep():
    source = (
        "import streamlit as st\n"
        "def inner():\n"
        "    with st.expander('why'):\n"
        "        st.write('x')\n"
        "def outer():\n"
        "    inner()\n"
        "with st.expander('register'):\n"
        "    outer()\n")
    assert _nesting_violations(source)


def test_the_check_allows_expanders_that_are_siblings():
    """Two expanders in a row are fine, and a checker that flagged them would
    be turned off within a week."""
    source = (
        "import streamlit as st\n"
        "with st.expander('one'):\n"
        "    st.write('x')\n"
        "with st.expander('two'):\n"
        "    st.write('y')\n")
    assert not _nesting_violations(source)


def test_the_check_allows_a_container_inside_an_expander():
    """Which is the fix that was applied: a bordered container nests happily."""
    source = (
        "import streamlit as st\n"
        "def facts():\n"
        "    box = st.container(border=True)\n"
        "    box.markdown('why')\n"
        "with st.expander('register'):\n"
        "    facts()\n")
    assert not _nesting_violations(source)

"""A Streamlit stub good enough to EXECUTE dashboard.py top to bottom.

Streamlit cannot be installed in this container (no PyPI), and a 1,500-line
single-file Streamlit script is exactly the kind of code where a KeyError or a
`None` reaching a format string hides until somebody clicks the tab during a
demo. So the widget layer is stubbed, every call is recorded, and the script is
run for real: the control flow, the payload handling and the formatting are all
genuinely exercised.

What this does NOT verify: layout, styling, or Streamlit's own behaviour. It
verifies that the code runs, that it does not raise, and that it renders no
error banners against representative payloads — including missing ones.
"""
from __future__ import annotations

import sys
import types


class Recorder:
    def __init__(self):
        self.calls: list[tuple] = []
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.infos: list[str] = []
        self.successes: list[str] = []
        self.fragments: list[dict] = []
        self.reruns = 0
        self.charts = 0
        self.metrics: list[tuple] = []


REC = Recorder()


class StreamlitAPIException(Exception):
    """The stub's copy of Streamlit's own exception, raised for the same
    reasons, so a rule the real library enforces is enforced here too."""


# Expanders currently open through a `with` block. Streamlit refuses to nest
# one expander inside another and it refuses with an exception, which takes the
# whole page down rather than degrading. That rule was not modelled here, so a
# helper that opens an expander could be called from inside one and the harness
# would pass while the real page raised the moment somebody opened that form.
# It is modelled now, because "the harness ran it" has to mean the page runs.
_OPEN_EXPANDERS: list[str] = []


class _Widget:
    """Anything you can call a widget method on: st, a column, an expander."""

    def __init__(self, name="root", answers=None, in_expander=False):
        self._name = name
        self._answers = answers if answers is not None else {}
        # Whether this handle's own ancestry already includes an expander. A
        # column taken from an expander carries the expander with it, so
        # `col.expander(...)` is a nested expander even when no `with` block is
        # open at the time.
        self._in_expander = in_expander

    # --- layout -------------------------------------------------------
    def columns(self, spec, **kw):
        n = spec if isinstance(spec, int) else len(spec)
        return [_Widget("%s.col%d" % (self._name, i), self._answers,
                        self._in_expander)
                for i in range(n)]

    def tabs(self, labels, **kw):
        return [_Ctx("%s.tab[%s]" % (self._name, label), self._answers,
                     self._in_expander)
                for label in labels]

    def container(self, **kw):
        return _Ctx("%s.container" % self._name, self._answers,
                    self._in_expander)

    def expander(self, label="", **kw):
        if self._in_expander or _OPEN_EXPANDERS:
            raise StreamlitAPIException(
                "Expanders may not be nested inside other expanders. "
                "%r was opened inside %r."
                % (label, self._name if self._in_expander
                   else _OPEN_EXPANDERS[-1]))
        # The label is page content — it is often the only text describing what
        # is inside — so it is recorded, not just used to name the context.
        self._record("expander", label)
        ctx = _Ctx("%s.expander[%s]" % (self._name, label), self._answers,
                   in_expander=True)
        ctx._is_expander = True
        return ctx

    def form(self, key=None, **kw):
        return _Ctx("%s.form" % self._name, self._answers, self._in_expander)

    def empty(self, **kw):
        return _Widget("%s.empty" % self._name, self._answers,
                       self._in_expander)

    def spinner(self, text="", **kw):
        return _Ctx("%s.spinner" % self._name, self._answers,
                    self._in_expander)

    def status(self, label="", **kw):
        return _Ctx("%s.status" % self._name, self._answers,
                    self._in_expander)

    def popover(self, label="", **kw):
        return _Ctx("%s.popover" % self._name, self._answers,
                    self._in_expander)

    # --- output -------------------------------------------------------
    def _record(self, kind, *a, **kw):
        REC.calls.append((kind, self._name, a, kw))

    def markdown(self, body="", **kw):
        self._record("markdown", body)
        _assert_rendered(body)

    def caption(self, body="", **kw):
        self._record("caption", body)
        _assert_rendered(body)

    def write(self, *a, **kw):
        self._record("write", *a)

    def title(self, body="", **kw):
        self._record("title", body)

    def header(self, body="", **kw):
        self._record("header", body)

    def subheader(self, body="", **kw):
        self._record("subheader", body)

    def text(self, body="", **kw):
        self._record("text", body)

    def code(self, body="", **kw):
        self._record("code", body)

    def latex(self, body="", **kw):
        self._record("latex", body)

    def divider(self, **kw):
        self._record("divider")

    def json(self, obj, **kw):
        self._record("json", obj)

    def table(self, data=None, **kw):
        self._record("table")

    def dataframe(self, data=None, **kw):
        self._record("dataframe")
        # A DataFrame built from mismatched-length columns raises on
        # construction, not here — but an EMPTY frame usually means the payload
        # shape was wrong, so it is worth noticing.
        try:
            if data is not None and hasattr(data, "empty") and data.empty:
                REC.warnings.append("empty dataframe at %s" % self._name)
        except Exception:
            pass

    def metric(self, label, value, delta=None, **kw):
        self._record("metric", label, value, delta)
        REC.metrics.append((label, value, delta))
        for part in (value, delta):
            if isinstance(part, str) and ("None" in part or "nan" in part):
                REC.errors.append("metric %r rendered %r" % (label, part))

    def line_chart(self, data=None, **kw):
        self._record("line_chart")
        REC.charts += 1

    def bar_chart(self, data=None, **kw):
        self._record("bar_chart")
        REC.charts += 1

    def area_chart(self, data=None, **kw):
        self._record("area_chart")
        REC.charts += 1

    def scatter_chart(self, data=None, **kw):
        self._record("scatter_chart")
        REC.charts += 1

    def vega_lite_chart(self, *a, **kw):
        self._record("vega_lite_chart")
        REC.charts += 1

    def bokeh_chart(self, *a, **kw):
        self._record("bokeh_chart")
        REC.charts += 1

    def graphviz_chart(self, *a, **kw):
        self._record("graphviz_chart")
        REC.charts += 1

    def link_button(self, label="", url="", **kw):
        self._record("link_button", label)

    def page_link(self, *a, **kw):
        self._record("page_link")

    def badge(self, body="", **kw):
        self._record("badge", body)

    def html(self, body="", **kw):
        self._record("html", body)

    def audio(self, *a, **kw):
        self._record("audio")

    def video(self, *a, **kw):
        self._record("video")

    def dialog(self, title="", **kw):
        return _Ctx("%s.dialog" % self._name, self._answers)

    def data_editor(self, data=None, **kw):
        self._record("data_editor")
        return data

    def segmented_control(self, label="", options=(), default=None, key=None, **kw):
        self._record("segmented_control", label, key)
        options = list(options)
        return self._answer(key or label,
                            default if default is not None
                            else (options[0] if options else None))

    def pills(self, label="", options=(), **kw):
        return self.segmented_control(label, options, **kw)

    def feedback(self, *a, **kw):
        self._record("feedback")
        return None

    def altair_chart(self, *a, **kw):
        self._record("altair_chart")
        REC.charts += 1

    def plotly_chart(self, *a, **kw):
        self._record("plotly_chart")
        REC.charts += 1

    def pyplot(self, *a, **kw):
        self._record("pyplot")

    def map(self, *a, **kw):
        self._record("map")

    def image(self, *a, **kw):
        self._record("image")

    def progress(self, *a, **kw):
        self._record("progress")
        return _Widget("%s.progress" % self._name, self._answers)

    def error(self, body="", **kw):
        self._record("error", body)
        REC.errors.append("%s: %s" % (self._name, str(body)[:200]))

    def warning(self, body="", **kw):
        self._record("warning", body)
        REC.warnings.append("%s: %s" % (self._name, str(body)[:200]))

    def info(self, body="", **kw):
        self._record("info", body)
        REC.infos.append(str(body)[:200])

    def success(self, body="", **kw):
        self._record("success", body)
        REC.successes.append(str(body)[:200])

    def exception(self, exc, **kw):
        self._record("exception", exc)
        REC.errors.append("exception rendered: %r" % (exc,))

    def toast(self, body="", **kw):
        self._record("toast", body)

    def balloons(self, **kw):
        self._record("balloons")

    def download_button(self, label, data=None, **kw):
        self._record("download_button", label)
        return self._answer(kw.get("key") or label, False)

    # --- inputs -------------------------------------------------------
    def _answer(self, key, default):
        if key in self._answers:
            return self._answers[key]
        return default

    def button(self, label="", key=None, **kw):
        self._record("button", label, key)
        return bool(self._answer(key or label, False))

    def form_submit_button(self, label="Submit", **kw):
        self._record("form_submit_button", label)
        return bool(self._answer(label, False))

    def checkbox(self, label="", value=False, key=None, **kw):
        self._record("checkbox", label, key)
        return bool(self._answer(key or label, value))

    def toggle(self, label="", value=False, key=None, **kw):
        self._record("toggle", label, key)
        return bool(self._answer(key or label, value))

    def text_input(self, label="", value="", key=None, **kw):
        self._record("text_input", label, key)
        return self._answer(key or label, value)

    def text_area(self, label="", value="", key=None, **kw):
        self._record("text_area", label, key)
        return self._answer(key or label, value)

    def number_input(self, label="", min_value=None, max_value=None,
                     value=None, step=None, key=None, **kw):
        self._record("number_input", label, key)
        chosen = self._answer(key or label, value)
        if chosen is None:
            chosen = min_value if min_value is not None else 0
        return chosen

    def slider(self, label="", min_value=None, max_value=None, value=None,
               step=None, key=None, **kw):
        self._record("slider", label, key)
        return self._answer(key or label,
                            value if value is not None else min_value)

    def select_slider(self, label="", options=(), value=None, key=None, **kw):
        self._record("select_slider", label, key)
        options = list(options)
        return self._answer(key or label,
                            value if value is not None
                            else (options[0] if options else None))

    def selectbox(self, label="", options=(), index=0, key=None, **kw):
        self._record("selectbox", label, key, list(options))
        options = list(options)
        if key in self._answers or label in self._answers:
            return self._answer(key or label, None)
        if not options:
            raise AssertionError(
                "selectbox %r at %s was given NO options — a picker with an "
                "empty list is a dead control" % (label, self._name))
        idx = index if isinstance(index, int) and 0 <= index < len(options) else 0
        return options[idx]

    def multiselect(self, label="", options=(), default=None, key=None, **kw):
        self._record("multiselect", label, key)
        return self._answer(key or label, list(default or []))

    def radio(self, label="", options=(), index=0, key=None, **kw):
        self._record("radio", label, key, list(options))
        options = list(options)
        if key in self._answers or label in self._answers:
            return self._answer(key or label, None)
        if not options:
            raise AssertionError("radio %r had no options" % label)
        return options[index if isinstance(index, int) else 0]

    def date_input(self, label="", value=None, key=None, **kw):
        self._record("date_input", label, key)
        return self._answer(key or label, value)

    def time_input(self, label="", value=None, key=None, **kw):
        self._record("time_input", label, key)
        return self._answer(key or label, value)

    def file_uploader(self, label="", key=None, **kw):
        self._record("file_uploader", label, key)
        return self._answer(key or label, None)

    def color_picker(self, label="", value="#000000", key=None, **kw):
        return self._answer(key or label, value)


class _Ctx(_Widget):
    """A widget that is also a context manager (container, expander, tab)."""

    _is_expander = False

    def __enter__(self):
        # Entering an expander makes every `st.<anything>` call inside the
        # block a child of it, which is how a nested expander gets created
        # without any handle being passed around.
        if self._is_expander:
            _OPEN_EXPANDERS.append(self._name)
        return self

    def __exit__(self, *exc):
        if self._is_expander and _OPEN_EXPANDERS:
            _OPEN_EXPANDERS.pop()
        return False


def _assert_rendered(body) -> None:
    """Catch the two failures that reach a user as visible nonsense."""
    if not isinstance(body, str):
        return
    for token in ("{'", "': ", "dict_keys(", "<built-in", "<function ",
                  "object at 0x"):
        if token in body:
            REC.errors.append("raw Python leaked into the page: %r"
                              % body[:160])
            return
    if "None" in body and "none" not in body.lower().replace("None", ""):
        # `None` inside prose is almost always an unguarded optional. Recorded
        # as a warning rather than an error: some copy legitimately says "none".
        REC.warnings.append("literal 'None' rendered: %r" % body[:160])


class _SessionState(dict):
    def __getattr__(self, item):
        try:
            return self[item]
        except KeyError:
            raise AttributeError(item)

    def __setattr__(self, key, value):
        self[key] = value


def _cache_data(func=None, **kwargs):
    """`st.cache_data`, as a pass-through that still exposes `.clear()`."""
    def wrap(fn):
        def inner(*a, **kw):
            return fn(*a, **kw)
        inner.clear = lambda: None
        inner.__wrapped__ = fn
        inner.__name__ = getattr(fn, "__name__", "cached")
        return inner
    return wrap(func) if callable(func) else wrap


def _fragment(func=None, *, run_every=None, **kwargs):
    """`st.fragment`. Records the wrap so a test can assert the refresh rate."""
    def wrap(fn):
        REC.fragments.append({"name": getattr(fn, "__name__", "?"),
                              "run_every": run_every})

        def inner(*a, **kw):
            return fn(*a, **kw)
        inner.__wrapped__ = fn
        inner.__name__ = getattr(fn, "__name__", "fragment")
        return inner
    return wrap(func) if callable(func) else wrap


def install(answers=None):
    """Put the stub in `sys.modules` and return the recorder."""
    global REC
    REC = Recorder()
    answers = answers or {}

    st = _Widget("st", answers)
    module = types.ModuleType("streamlit")
    for name in dir(st):
        if name.startswith("_"):
            continue
        setattr(module, name, getattr(st, name))

    module.set_page_config = lambda *a, **kw: REC.calls.append(("set_page_config", "st", a, kw))
    module.session_state = _SessionState()
    module.cache_data = _cache_data
    module.cache_resource = _cache_data
    module.fragment = _fragment
    module.experimental_fragment = _fragment
    module.stop = lambda: (_ for _ in ()).throw(SystemExit("st.stop()"))

    def _rerun(*a, **kw):
        REC.reruns += 1
    module.rerun = _rerun
    module.experimental_rerun = _rerun

    module.sidebar = _Ctx("st.sidebar", answers)
    module.columns = st.columns
    module.tabs = st.tabs
    module.container = st.container
    module.expander = st.expander
    module.spinner = st.spinner
    module.status = st.status
    module.form = st.form
    module.empty = st.empty

    components_v1 = types.ModuleType("streamlit.components.v1")
    components_v1.html = lambda *a, **kw: REC.calls.append(("components.html", "st", (), {}))
    components_v1.iframe = lambda *a, **kw: None
    components = types.ModuleType("streamlit.components")
    components.v1 = components_v1
    module.components = components

    sys.modules["streamlit"] = module
    sys.modules["streamlit.components"] = components
    sys.modules["streamlit.components.v1"] = components_v1
    return REC

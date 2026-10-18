/* ColdProof SA platform: the behaviour pages need, and nothing else.
 *
 * Page updates (live refresh, forms that answer in place) are done by htmx.
 * Charts are drawn by uPlot. Both are loaded before this file, from the
 * platform itself. This file adds:
 *   - charts: builds each uPlot chart from the JSON the server wrote into the
 *     page, keeps a zoom across the live refresh, resizes with the window;
 *   - keeping expanders open across a live refresh;
 *   - "type the id to confirm" buttons;
 *   - telling the user when a form's inputs no longer match the result shown.
 * No inline script anywhere: the Content-Security-Policy forbids it.
 */
(function () {
  "use strict";

  var COLORS = { s0: "#1f4e9c", s1: "#007749", s2: "#c77700", s3: "#e03c31", limit: "#6b6b6b" };
  var zooms = {};          // chart id -> {min, max}: survives the 5-second refresh
  var hidden = {};         // chart id -> {series label: true}: legend toggles survive too

  function fmt(v, unit) {
    if (v == null || isNaN(v)) return "–";
    var a = Math.abs(v);
    var s = a >= 1000 ? Math.round(v).toLocaleString("en-ZA") : a >= 100 ? v.toFixed(0) : a >= 10 ? v.toFixed(1) : v.toFixed(2);
    return unit ? s + " " + unit : s;
  }

  function bandPlugin(band) {
    return {
      hooks: {
        drawClear: function (u) {
          if (!band) return;
          var ctx = u.ctx;
          var top = u.valToPos(band[1], "y", true), bot = u.valToPos(band[0], "y", true);
          ctx.save();
          ctx.fillStyle = "rgba(0,119,73,0.09)";
          ctx.fillRect(u.bbox.left, Math.min(top, bot), u.bbox.width, Math.abs(bot - top));
          ctx.restore();
        }
      }
    };
  }

  function buildChart(fig) {
    if (!window.uPlot) return;
    var spec;
    try { spec = JSON.parse(fig.dataset.spec || "{}"); } catch (e) { return; }
    var host = fig.querySelector(".uhost");
    if (!host || !spec.x || !spec.x.length) return;
    if (fig._u) { fig._u.destroy(); fig._u = null; }
    host.innerHTML = "";
    fig._spec = fig.dataset.spec;
    host.style.minHeight = (spec.height || 220) + 60 + "px";   // no collapse while drawing
    var id = fig.dataset.chartId || "";
    var isBar = spec.kind === "bar", isScatter = spec.kind === "scatter";
    var unit = spec.yUnit || "";
    var data = [spec.x];
    var series = [{
      label: isBar ? "Item" : (spec.xLabel || (spec.xTime ? "Time" : "x")),
      value: isBar ? function (u, v) { return v == null ? "–" : spec.categories[v]; }
        : spec.xTime ? function (u, v) { return v == null ? "–" : new Date(v * 1000).toLocaleString("en-ZA", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" }); }
        : function (u, v) { return fmt(v, ""); }
    }];
    (spec.series || []).forEach(function (s, i) {
      data.push(s.values);
      var color = COLORS[s.style] || COLORS["s" + (i % 4)];
      var opt = {
        label: s.name, stroke: color, width: s.style === "limit" ? 1 : 2,
        dash: s.style === "limit" ? [6, 5] : undefined, spanGaps: true,
        show: !(hidden[id] && hidden[id][s.name]),
        value: function (u, v) { return fmt(v, unit); },
        points: { show: s.points || isScatter || (s.values.length < 40 && s.style !== "limit"), size: isScatter ? 7 : 5, stroke: color, fill: color }
      };
      if (isBar) { opt.paths = uPlot.paths.bars({ size: [0.6, 70] }); opt.fill = color; opt.points = { show: false }; }
      if (isScatter && s.style !== "limit") { opt.paths = function () { return null; }; }
      series.push(opt);
    });
    var width = Math.max(280, host.clientWidth || fig.clientWidth || 600);
    var opts = {
      width: width, height: spec.height || 220, series: series,
      scales: { x: isBar ? { time: false, range: [-0.5, spec.x.length - 0.5] } : { time: !!spec.xTime } },
      axes: [
        isBar ? { values: function (u, vals) { return vals.map(function (v) { return Number.isInteger(v) ? (spec.categories[v] || "") : ""; }); }, rotate: -30, size: 70, gap: 4 }
          : { stroke: "#4d4d4d", grid: { stroke: "#ececea" } },
        { stroke: "#4d4d4d", grid: { stroke: "#ececea" }, label: unit, labelSize: 20, size: 56,
          values: function (u, vals) { return vals.map(function (v) { return fmt(v, ""); }); } }
      ],
      cursor: { drag: { x: !isBar, y: false }, points: { size: 8 } },
      legend: { live: true },
      plugins: [bandPlugin(spec.band)],
      hooks: {
        setScale: [function (u, key) {
          if (key !== "x" || isBar) return;
          var lo = spec.x[0], hi = spec.x[spec.x.length - 1];
          var mn = u.scales.x.min, mx = u.scales.x.max;
          if (mn > lo + 1e-9 || mx < hi - 1e-9) zooms[id] = { min: mn, max: mx }; else delete zooms[id];
        }],
        setSeries: [function (u, idx, o) {
          if (idx == null || !o || o.show == null) return;
          hidden[id] = hidden[id] || {};
          hidden[id][u.series[idx].label] = !o.show;
        }]
      }
    };
    fig._u = new uPlot(opts, data, host);
    fig._kind = spec.kind; fig._nseries = series.length;
    if (zooms[id]) fig._u.setScale("x", zooms[id]);
    styleLegend(fig._u, spec);
    var uu = fig._u; setTimeout(function () { showLatest(uu); }, 0);
    fig._u.over.addEventListener("mouseleave", function () { setTimeout(function () { showLatest(fig._u); }, 0); });
    if (!fig._ro && window.ResizeObserver) {
      fig._ro = new ResizeObserver(function () {
        if (fig._u && host.clientWidth && Math.abs(host.clientWidth - fig._u.width) > 4) {
          fig._u.setSize({ width: host.clientWidth, height: spec.height || 220 });
        }
      });
      fig._ro.observe(host);
    }
  }

  // Legend: a filled swatch in the line's own colour (dashed for limits), so
  // it is obvious which line is which; and when the pointer is not on the
  // chart, the legend shows the latest values rather than dashes.
  function styleLegend(u, spec) {
    var rows = u.root.querySelectorAll(".u-legend .u-series");
    Array.prototype.forEach.call(rows, function (row, i) {
      if (i === 0) { row.classList.add("u-xrow"); return; }
      var m = row.querySelector(".u-marker");
      var meta = (spec.series || [])[i - 1] || {};
      var color = COLORS[meta.style] || COLORS["s" + ((i - 1) % 4)];
      if (!m) return;
      m.style.background = meta.style === "limit" ? "transparent" : color;
      m.style.borderColor = color;
      m.style.borderStyle = meta.style === "limit" ? "dashed" : "solid";
      row.classList.toggle("u-limit", meta.style === "limit");
    });
  }
  function showLatest(u) {
    if (!u || u.cursor.idx != null) return;
    var n = u.data[0].length;
    if (n) { u.setLegend({ idx: n - 1 }); }
  }
  // Update a live chart in place: same canvas, new numbers. This is what makes
  // the five-second refresh silent; rebuilding a chart is what made it blink.
  function updateChart(fig) {
    if (fig._spec === fig.dataset.spec) return true;
    var spec;
    try { spec = JSON.parse(fig.dataset.spec || "{}"); } catch (e) { return false; }
    var u = fig._u;
    if (!u || !spec.x || spec.kind !== fig._kind || (spec.series || []).length + 1 !== fig._nseries) return false;
    var data = [spec.x];
    spec.series.forEach(function (s) { data.push(s.values); });
    var id = fig.dataset.chartId || "";
    u.setData(data, !zooms[id]);
    if (zooms[id]) u.setScale("x", zooms[id]);
    fig._spec = fig.dataset.spec;
    showLatest(u);
    return true;
  }

  function destroyCharts(root) {
    root.querySelectorAll("figure.uchart").forEach(function (fig) {
      if (fig._ro) { fig._ro.disconnect(); fig._ro = null; }
      if (fig._u) { fig._u.destroy(); fig._u = null; }
    });
  }

  // --- confirm-by-typing ----------------------------------------------------
  function initConfirm(root) {
    root.querySelectorAll("input[data-must-equal]").forEach(function (input) {
      if (input.dataset.ready) return;
      input.dataset.ready = "1";
      var button = document.getElementById(input.dataset.enables);
      function check() { if (button) button.disabled = input.value.trim() !== input.dataset.mustEqual; }
      input.addEventListener("input", check);
      check();
    });
  }

  // --- stale result notice -------------------------------------------------------
  function initStaleWatch(root) {
    root.querySelectorAll("form[data-stale-watch]").forEach(function (form) {
      if (form.dataset.ready) return;
      form.dataset.ready = "1";
      form.addEventListener("change", function () {
        var note = document.getElementById(form.dataset.staleWatch);
        if (note && note.dataset.hasResult === "1") note.hidden = false;
      });
    });
  }

  // --- auto-submit selects (a change re-renders the panel it drives) ---------------
  function initAutoSubmit(root) {
    root.querySelectorAll("[data-autosubmit]").forEach(function (el) {
      if (el.dataset.ready) return;
      el.dataset.ready = "1";
      el.addEventListener("change", function () {
        var f = el.form;
        if (!f) return;
        // htmx only acts on a submit event for a form it manages. A plain
        // GET form (the Guidance appliance picker, the request filter)
        // ignores a synthetic event, so the page never changed: submit it
        // for real instead.
        var managed = f.hasAttribute("hx-get") || f.hasAttribute("hx-post") ||
                      f.hasAttribute("hx-put") || f.hasAttribute("hx-delete");
        if (managed && window.htmx) { window.htmx.trigger(f, "submit"); }
        else if (f.requestSubmit) { f.requestSubmit(); }
        else { f.submit(); }
      });
    });
  }

  // --- "?" help icons -----------------------------------------------------------
  // Each "?" carries its explanation in a title attribute, which a browser shows
  // only after a slow hover with a mouse: never on a click, a tap or the
  // keyboard. So the text is moved to data-tip and shown by CSS on hover, on
  // keyboard focus, and on click or tap (toggled). Re-run after every swap,
  // because a live refresh can bring the title attribute back.
  function initHelp(root) {
    root.querySelectorAll(".help[title]").forEach(function (el) {
      var tip = el.getAttribute("title");
      el.removeAttribute("title");
      if (!tip) return;
      el.dataset.tip = tip;
      el.setAttribute("tabindex", "0");
      el.setAttribute("role", "button");
      el.setAttribute("aria-label", "More information: " + tip);
    });
  }
  function closeHelp(except) {
    document.querySelectorAll(".help.open").forEach(function (el) {
      if (el !== except) el.classList.remove("open");
    });
  }
  document.addEventListener("click", function (evt) {
    var el = evt.target.closest && evt.target.closest(".help[data-tip]");
    if (el) {
      // A "?" inside a <label> must not also focus or tick the field.
      evt.preventDefault();
      evt.stopPropagation();
      closeHelp(el);
      el.classList.toggle("open");
      return;
    }
    closeHelp(null);
  }, true);
  document.addEventListener("keydown", function (evt) {
    var el = evt.target.closest && evt.target.closest(".help[data-tip]");
    if (evt.key === "Escape") { closeHelp(null); return; }
    if (el && (evt.key === "Enter" || evt.key === " ")) {
      evt.preventDefault();
      closeHelp(el);
      el.classList.toggle("open");
    }
  });

  function init(root) {
    root = root || document;
    initHelp(root.querySelectorAll ? root : document);
    var figs = root.matches && root.matches("figure.uchart") ? [root] : root.querySelectorAll("figure.uchart");
    Array.prototype.forEach.call(figs, function (fig) {
      if (fig._u && updateChart(fig)) return;
      // A chart inside a closed expander has no width yet; draw it when opened.
      if (fig.offsetParent === null) { fig.dataset.pending = "1"; return; }
      buildChart(fig);
    });
    initConfirm(root);
    initStaleWatch(root);
    initAutoSubmit(root);
  }

  // --- what the user is working on ---------------------------------------------------
  // A field the user has typed in or changed. A live refresh never overwrites
  // it, whether or not it still has focus, until its form is submitted.
  var edited = new WeakSet();
  function markEdited(evt) {
    var t = evt.target;
    if (t && /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)) {
      edited.add(t);
      if (t.form) { t.form._cpDirty = true; }
    }
  }
  document.addEventListener("input", markEdited, true);
  document.addEventListener("change", markEdited, true);
  function clearEdited(form) {
    if (!form || !form.elements) return;
    form._cpDirty = false;
    Array.prototype.forEach.call(form.elements, function (el) { edited.delete(el); });
  }
  document.addEventListener("submit", function (evt) { clearEdited(evt.target); }, true);

  // A "live" request is one the page makes by itself: a timed refresh, or a
  // refresh another panel asked for. The user did not press anything.
  function isLive(elt) {
    var t = (elt && elt.getAttribute && elt.getAttribute("hx-trigger")) || "";
    return /\bevery\b|cp-refresh|cp-feed|cp-estate/.test(t);
  }
  function busyIn(region) {
    if (!region || !region.querySelectorAll) return false;
    // Only while the user is in a field right now. A form they filled and left
    // keeps refreshing around them; the morph rules above keep their values.
    var a = document.activeElement;
    return !!(a && region.contains(a) && /^(INPUT|TEXTAREA|SELECT)$/.test(a.tagName));
  }

  // --- silent refresh (idiomorph) ---------------------------------------------------
  // Live panels are morphed, not replaced: only what changed is touched. Three
  // rules keep that invisible to the person reading: a chart's drawing surface
  // is never rebuilt (its numbers are updated above), an expander stays as the
  // user left it, and a field someone is typing in is not overwritten.
  function morphRules() {
    if (!window.Idiomorph) return;
    var d = window.Idiomorph.defaults;
    d.ignoreActiveValue = true;
    d.callbacks.beforeNodeMorphed = function (oldNode) {
      return !(oldNode.classList && oldNode.classList.contains("uhost"));
    };
    d.callbacks.beforeAttributeUpdated = function (name, node) {
      if (name === "open" && node.tagName === "DETAILS") return false;
      if (name === "style" && node.classList && node.classList.contains("uhost")) return false;
      if ((name === "data-ready" || name === "data-pending") ) return false;
      // Never reset what the user typed, ticked or chose.
      if ((name === "value" || name === "checked") && edited.has(node)) return false;
      if (name === "selected" && node.parentElement && edited.has(node.closest("select"))) return false;
      return true;
    };
    d.callbacks.beforeNodeRemoved = function (node) {
      if (node.matches && node.matches("figure.uchart")) {
        if (node._ro) { node._ro.disconnect(); node._ro = null; }
        if (node._u) { node._u.destroy(); node._u = null; }
      } else if (node.querySelectorAll) { destroyCharts(node); }
      return true;
    };
  }

  document.addEventListener("DOMContentLoaded", function () { morphRules(); init(document); });
  document.addEventListener("toggle", function (evt) {
    var d = evt.target;
    if (d.tagName === "DETAILS" && d.open) {
      d.querySelectorAll("figure.uchart[data-pending]").forEach(function (fig) {
        delete fig.dataset.pending; buildChart(fig);
      });
    }
  }, true);

  // --- htmx integration ------------------------------------------------------------
  var openBefore = {};
  var scrollBefore = null;
  // Live refreshes: skipped while the page is hidden or while the user is
  // working inside the part that would be refreshed.
  document.addEventListener("htmx:beforeRequest", function (evt) {
    var elt = evt.detail.elt;
    if (!isLive(elt)) {
      if (elt && elt.tagName === "FORM") clearEdited(elt);
      return;
    }
    var region = evt.detail.target || elt;
    if (document.hidden || busyIn(region)) { evt.preventDefault(); }
  });
  // Automatic refreshes say so, so that the server does not count them as the
  // person being at the computer: the idle sign-out must still happen on a
  // monitor left open on a shared clinic PC.
  document.addEventListener("htmx:configRequest", function (evt) {
    if (isLive(evt.detail.elt)) { evt.detail.headers["X-CP-Background"] = "1"; }
  });

  document.addEventListener("htmx:beforeSwap", function (evt) {
    if (isLive(evt.detail.elt)) {
      var status = evt.detail.xhr ? evt.detail.xhr.status : 200;
      if (status >= 400 || status === 0) {
        // A live refresh that failed keeps the last good picture and says it
        // is stale, instead of swapping an error page in and moving the page.
        evt.detail.shouldSwap = false;
        var badge = document.querySelector(".live");
        if (badge) badge.classList.add("stale");
        return;
      }
      scrollBefore = window.scrollY;
    } else {
      scrollBefore = null;
    }
    var target = evt.detail.target;
    openBefore = {};
    if (target) {
      if (target.matches && target.matches("details[id]")) { openBefore[target.id] = target.open; }
      target.querySelectorAll("details[id]").forEach(function (d) { openBefore[d.id] = d.open; });
      var how = (evt.detail.elt && evt.detail.elt.getAttribute && evt.detail.elt.getAttribute("hx-swap")) || "";
      if (how.indexOf("morph") !== 0) destroyCharts(target);
    }
    // Show the server's answer for refusals and errors too; they are written
    // to be read, not hidden.
    if (evt.detail.xhr && evt.detail.xhr.status >= 400) {
      evt.detail.shouldSwap = true;
      evt.detail.isError = false;
    }
  });
  document.addEventListener("htmx:afterSwap", function (evt) {
    var target = evt.detail.target;
    if (target && target.querySelectorAll) {
      target.querySelectorAll("[data-result-mark]").forEach(function (m) {
        var note = document.getElementById(m.dataset.resultMark);
        if (note) { note.hidden = true; note.dataset.hasResult = "1"; }
      });
    }
    Object.keys(openBefore).forEach(function (id) {
      var d = document.getElementById(id);
      if (d && d.tagName === "DETAILS") d.open = openBefore[id];
    });
  });
  document.addEventListener("htmx:afterSettle", function () {
    init(document);
    if (scrollBefore !== null && Math.abs(window.scrollY - scrollBefore) > 1) {
      window.scrollTo(window.scrollX, scrollBefore);
    }
    scrollBefore = null;
    var badge = document.querySelector(".live.stale");
    if (badge) badge.classList.remove("stale");
  });
  // A live panel that cannot reach the server keeps its last values and says so.
  document.addEventListener("htmx:sendError", function (evt) {
    var el = evt.detail.elt;
    var badge = el && el.querySelector && el.querySelector(".live");
    if (badge) { badge.classList.add("stale"); }
  });
})();

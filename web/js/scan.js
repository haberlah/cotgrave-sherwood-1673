// Classic-script interactive 1673 Facsimile Pan/Zoom Viewer with 3-column SVG overlay.
// Works identically over file:// and http:// with zero ES-module CORS requirements.
(function (global) {
  'use strict';

  function createScanViewer(opts) {
    var root = document.createElement('div');
    root.className = 'c1673-scan';

    var bar = document.createElement('div');
    bar.className = 'c1673-scan-bar';

    var labelEl = document.createElement('span');
    labelEl.className = 'c1673-mono';
    labelEl.textContent = opts.label || 'Facsimile';

    var controls = document.createElement('div');
    controls.className = 'c1673-scan-controls';

    function makeBtn(text, ariaLabel, onClick) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'pp-button pp-button--sm';
      b.textContent = text;
      b.setAttribute('aria-label', ariaLabel);
      b.addEventListener('click', onClick);
      return b;
    }

    var pctEl = document.createElement('span');
    pctEl.className = 'c1673-mono';
    pctEl.style.minWidth = '42px';
    pctEl.style.textAlign = 'right';
    pctEl.textContent = '100%';

    var view = document.createElement('div');
    view.className = 'c1673-scan-view';
    view.setAttribute('tabindex', '0');
    view.setAttribute('role', 'region');
    view.setAttribute('aria-label', 'Interactive 1673 dictionary scan viewer. Drag to pan, scroll to zoom.');

    var stage = document.createElement('div');
    stage.className = 'c1673-scan-stage';
    view.appendChild(stage);

    var z = 1, x = 0, y = 0;
    var tz = 1, tx = 0, ty = 0;
    var raf = 0, touched = false;
    var stageW = 600, stageH = 980;
    var pageBox = null;
    var Z_MIN = 0.25, Z_MAX = 8.0;

    function clampZ(v) { return Math.min(Z_MAX, Math.max(Z_MIN, v)); }

    function clampPan() {
      var r = view.getBoundingClientRect();
      var mx = Math.max(0, (stageW * tz + r.width) / 2 - 60);
      var my = Math.max(0, (stageH * tz + r.height) / 2 - 60);
      tx = Math.min(mx, Math.max(-mx, tx));
      ty = Math.min(my, Math.max(-my, ty));
    }

    function renderTransform() {
      if (pageBox) {
        pageBox.style.width = (stageW * z).toFixed(1) + 'px';
        pageBox.style.height = (stageH * z).toFixed(1) + 'px';
      }
      stage.style.transform = 'translate(calc(-50% + ' + x.toFixed(1) + 'px), calc(-50% + ' + y.toFixed(1) + 'px))';
      pctEl.textContent = Math.round(z * 100) + '%';
    }

    function step() {
      raf = 0;
      var k = 0.28;
      x += (tx - x) * k;
      y += (ty - y) * k;
      z += (tz - z) * k;
      if (Math.abs(tx - x) < 0.3 && Math.abs(ty - y) < 0.3 && Math.abs(tz - z) < 0.002) {
        x = tx; y = ty; z = tz;
        renderTransform();
        return;
      }
      renderTransform();
      raf = requestAnimationFrame(step);
    }

    function kick(snap) {
      clampPan();
      if (snap) {
        if (raf) { cancelAnimationFrame(raf); raf = 0; }
        x = tx; y = ty; z = tz;
        renderTransform();
        return;
      }
      if (!raf) raf = requestAnimationFrame(step);
    }

    function fit(snap) {
      var r = view.getBoundingClientRect();
      if (!r.width || !r.height) return;
      tz = clampZ(Math.min((r.width - 28) / Math.max(1, stageW), (r.height - 28) / Math.max(1, stageH)));
      tx = 0;
      ty = 0;
      touched = false;
      kick(!!snap);
    }

    function focusColumn(colIndex, snap, yFrac) {
      if (!opts.frame || !opts.origWidth || !opts.origHeight || !colIndex) {
        fit(snap);
        return;
      }
      var r = view.getBoundingClientRect();
      if (!r.width || !r.height) return;
      var f = opts.frame;
      var xs = [f.x_left, f.x_div1, f.x_div2, f.x_right];
      var cx0 = xs[colIndex - 1] / opts.origWidth;
      var cx1 = xs[colIndex] / opts.origWidth;
      var colFracW = Math.max(0.2, cx1 - cx0);
      var colMidFracX = (cx0 + cx1) * 0.5;
      // Fit column comfortably into viewer width
      tz = clampZ(Math.min(2.6, (r.width - 40) / (stageW * colFracW)));
      tx = -(colMidFracX - 0.5) * stageW * tz;
      // Vertically center on exact entry highlight box [y0, y1] (0..1000) if provided, else fallback yFrac
      var targetPageFracY;
      if (opts.highlightSpan && opts.highlightSpan.length === 2) {
        targetPageFracY = ((opts.highlightSpan[0] + opts.highlightSpan[1]) * 0.5) / 1000.0;
      } else {
        var bodyTopFrac = f.y_header_bot / opts.origHeight;
        var bodyBotFrac = f.y_frame_bot / opts.origHeight;
        var frac = (typeof yFrac === 'number' && isFinite(yFrac)) ? Math.max(0, Math.min(1, yFrac)) : 0.08;
        targetPageFracY = bodyTopFrac + frac * (bodyBotFrac - bodyTopFrac);
      }
      ty = -(targetPageFracY - 0.5) * stageH * tz;
      touched = false;
      kick(!!snap);
    }

    function zoomAt(clientX, clientY, factor) {
      var r = view.getBoundingClientRect();
      var px = clientX - (r.left + r.width / 2);
      var py = clientY - (r.top + r.height / 2);
      var z2 = clampZ(tz * factor);
      tx = px - (px - tx) * (z2 / tz);
      ty = py - (py - ty) * (z2 / tz);
      tz = z2;
      kick(false);
    }

    // Build page + SVG 3-column overlay
    pageBox = document.createElement('div');
    pageBox.className = 'c1673-scan-page';
    pageBox.style.width = stageW + 'px';
    pageBox.style.height = stageH + 'px';

    var img = document.createElement('img');
    img.alt = opts.alt || '1673 Cotgrave dictionary leaf scan';
    img.src = opts.src;
    img.decoding = 'async';
    img.addEventListener('load', function () {
      if (img.naturalWidth && img.naturalHeight) {
        stageW = 620;
        stageH = Math.round(stageW * (img.naturalHeight / img.naturalWidth));
        renderTransform();
        if (opts.activeCol && opts.autoFocusCol) {
          focusColumn(opts.activeCol, true, opts.focusYFrac);
        } else {
          fit(true);
        }
      }
    });
    img.addEventListener('error', function () {
      pageBox.innerHTML = '<div class="pp-state"><p class="pp-state__title">Scan image unavailable</p><p class="pp-state__text">' + (opts.src || '') + '</p></div>';
    });
    pageBox.appendChild(img);

    if (opts.frame && opts.origWidth && opts.origHeight) {
      var NS = 'http://www.w3.org/2000/svg';
      var svg = document.createElementNS(NS, 'svg');
      svg.setAttribute('class', 'c1673-scan-svg');
      svg.setAttribute('viewBox', '0 0 1000 1000');
      svg.setAttribute('preserveAspectRatio', 'none');
      var f = opts.frame;
      var xs = [f.x_left, f.x_div1, f.x_div2, f.x_right];
      var y0 = (f.y_header_bot / opts.origHeight) * 1000;
      var y1 = (f.y_frame_bot / opts.origHeight) * 1000;
      for (var c = 1; c <= 3; c++) {
        var rx0 = (xs[c - 1] / opts.origWidth) * 1000;
        var rx1 = (xs[c] / opts.origWidth) * 1000;
        var rect = document.createElementNS(NS, 'rect');
        rect.setAttribute('x', rx0.toFixed(1));
        rect.setAttribute('y', y0.toFixed(1));
        rect.setAttribute('width', Math.max(1, rx1 - rx0).toFixed(1));
        rect.setAttribute('height', Math.max(1, y1 - y0).toFixed(1));
        rect.setAttribute('class', 'c1673-col-rect' + (opts.activeCol === c ? ' is-active' : ''));
        var title = document.createElementNS(NS, 'title');
        title.textContent = 'Column ' + c + (opts.headers && opts.headers[c - 1] ? ' (' + opts.headers[c - 1] + ')' : '') + ' — click to focus';
        rect.appendChild(title);
        (function (colNum) {
          rect.addEventListener('click', function (ev) {
            ev.stopPropagation();
            if (opts.onSelectColumn) opts.onSelectColumn(colNum);
          });
        })(c);
        svg.appendChild(rect);
      }

      // Draw exact entry-level rubric highlight box when an entry [y0, y1] span is active
      if (opts.activeCol && opts.highlightSpan && opts.highlightSpan.length === 2) {
        var hx0 = (xs[opts.activeCol - 1] / opts.origWidth) * 1000;
        var hx1 = (xs[opts.activeCol] / opts.origWidth) * 1000;
        var hy0 = Math.max(0, Number(opts.highlightSpan[0]));
        var hy1 = Math.min(1000, Number(opts.highlightSpan[1]));
        var hRect = document.createElementNS(NS, 'rect');
        hRect.setAttribute('x', (hx0 + 2).toFixed(1));
        hRect.setAttribute('y', hy0.toFixed(1));
        hRect.setAttribute('width', Math.max(4, (hx1 - hx0) - 4).toFixed(1));
        hRect.setAttribute('height', Math.max(6, hy1 - hy0).toFixed(1));
        hRect.setAttribute('rx', '2');
        hRect.setAttribute('class', 'c1673-entry-rect');
        svg.appendChild(hRect);
      }

      pageBox.appendChild(svg);
    }

    stage.appendChild(pageBox);

    // Controls (exact Hallstrom 1.3x button step + smooth exponential wheel/pinch)
    controls.appendChild(makeBtn('−', 'Zoom out', function () {
      var r = view.getBoundingClientRect();
      touched = true;
      zoomAt(r.left + r.width / 2, r.top + r.height / 2, 1 / 1.3);
    }));
    controls.appendChild(pctEl);
    controls.appendChild(makeBtn('+', 'Zoom in', function () {
      var r = view.getBoundingClientRect();
      touched = true;
      zoomAt(r.left + r.width / 2, r.top + r.height / 2, 1.3);
    }));
    controls.appendChild(makeBtn('Fit', 'Fit full leaf', function () { fit(false); }));
    if (opts.activeCol) {
      controls.appendChild(makeBtn('Col ' + opts.activeCol, 'Zoom to active column', function () {
        focusColumn(opts.activeCol, false, opts.focusYFrac);
      }));
    }
    if (opts.onLightbox) {
      controls.appendChild(makeBtn('Expand', 'Open fullscreen scan lightbox', function () {
        opts.onLightbox(opts.src, opts.label || '');
      }));
    }

    bar.appendChild(labelEl);
    bar.appendChild(controls);
    root.appendChild(bar);
    root.appendChild(view);

    // Wheel & trackpad pinch zoom (exact Taronga Hallstrom scan.js exponential curve)
    view.addEventListener('wheel', function (e) {
      e.preventDefault();
      touched = true;
      var unit = e.deltaMode === 1 ? 16 : 1;
      var speed = e.ctrlKey ? 0.011 : 0.0022;
      zoomAt(e.clientX, e.clientY, Math.exp(-e.deltaY * unit * speed));
    }, { passive: false });

    // Double-click toggles 200% zoom / Fit (matching Hallstrom scan.js)
    view.addEventListener('dblclick', function (e) {
      e.preventDefault();
      if (tz > 1.35) fit(false);
      else { touched = true; zoomAt(e.clientX, e.clientY, 2.0 / tz); }
    });

    // Pointer drag pan
    var dragging = false, sx = 0, sy = 0, stx = 0, sty = 0;
    view.addEventListener('pointerdown', function (e) {
      if (e.button !== 0) return;
      dragging = true;
      touched = true;
      sx = e.clientX; sy = e.clientY;
      stx = tx; sty = ty;
      view.classList.add('is-dragging');
      view.setPointerCapture(e.pointerId);
    });
    view.addEventListener('pointermove', function (e) {
      if (!dragging) return;
      tx = stx + (e.clientX - sx);
      ty = sty + (e.clientY - sy);
      kick(true);
    });
    function endDrag(e) {
      if (!dragging) return;
      dragging = false;
      view.classList.remove('is-dragging');
      try { view.releasePointerCapture(e.pointerId); } catch (_) {}
    }
    view.addEventListener('pointerup', endDrag);
    view.addEventListener('pointercancel', endDrag);

    if (typeof ResizeObserver !== 'undefined') {
      var ro = new ResizeObserver(function () {
        if (!touched) {
          if (opts.activeCol && opts.autoFocusCol) focusColumn(opts.activeCol, true, opts.focusYFrac);
          else fit(true);
        } else {
          kick(true);
        }
      });
      ro.observe(view);
    }

    // Keyboard pan/zoom when focused
    view.addEventListener('keydown', function (e) {
      if (e.key === '+' || e.key === '=') {
        e.preventDefault();
        var r = view.getBoundingClientRect();
        zoomAt(r.left + r.width / 2, r.top + r.height / 2, 1.25);
      } else if (e.key === '-') {
        e.preventDefault();
        var r2 = view.getBoundingClientRect();
        zoomAt(r2.left + r2.width / 2, r2.top + r2.height / 2, 0.8);
      } else if (e.key === '0') {
        e.preventDefault(); fit(false);
      }
    });

    // Fit once mounted in layout
    requestAnimationFrame(function () {
      if (opts.activeCol && opts.autoFocusCol) focusColumn(opts.activeCol, true, opts.focusYFrac);
      else fit(true);
    });

    return {
      el: root,
      fit: fit,
      focusColumn: focusColumn
    };
  }

  global.CotgraveScan = { createScanViewer: createScanViewer };
})(window);

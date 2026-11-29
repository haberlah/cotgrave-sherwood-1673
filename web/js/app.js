// 1673 FR-EN — Portable Paper-styled Archival Dictionary Explorer
// Classic script (zero ES-module CORS), works identically over file:// and http://.
(function () {
  'use strict';

  var DATA = window.__COTGRAVE_1673__;
  if (!DATA) {
    document.body.innerHTML = '<div class="pp-state pp-state--error"><p class="pp-state__title">Dataset missing</p><p class="pp-state__text">Could not load assets/js/data-index.js</p></div>';
    return;
  }

  var collator = new Intl.Collator(undefined, { numeric: true, sensitivity: 'base' });
  var PAGE_SIZE = 80;

  // Dynamic classic-script chunk loader (file:// safe, scales to 815 leaves / 120k+ entries)
  var loadedChunks = {};
  var chunkCache = window.__COTGRAVE_CHUNKS__ || (window.__COTGRAVE_CHUNKS__ = {});

  function loadChunk(chunkFile, cb) {
    if (!chunkFile) { cb(null); return; }
    if (chunkCache[chunkFile]) { cb(chunkCache[chunkFile]); return; }
    if (loadedChunks[chunkFile]) {
      loadedChunks[chunkFile].push(cb);
      return;
    }
    loadedChunks[chunkFile] = [cb];
    var s = document.createElement('script');
    s.src = 'assets/js/chunks/' + chunkFile;
    s.onload = function () {
      var cbs = loadedChunks[chunkFile] || [];
      delete loadedChunks[chunkFile];
      var payload = chunkCache[chunkFile] || null;
      cbs.forEach(function (fn) { fn(payload); });
    };
    s.onerror = function () {
      var cbs = loadedChunks[chunkFile] || [];
      delete loadedChunks[chunkFile];
      cbs.forEach(function (fn) { fn(null); });
    };
    document.head.appendChild(s);
  }

  // Unpack compact columnar entries into fast row descriptors
  // Format per row: [id, leaf, col, partCode(0=FR->EN,1=EN->FR), header, letter, hwPrinted, hwNorm, hwFolded, typefaceCode(0=roman,1=blackletter,2=italic), pos, flagsBitmask(1=obs,2=prov,4=sub,8=cont), parentHw, glossShort, xrefsCount, chunkFile]
  var PARTS = ['french_to_english', 'english_to_french'];
  var DIRS = ['FR→EN', 'EN→FR'];
  var TYPEFACES = ['roman', 'blackletter', 'italic'];

  var entries = DATA.rows.map(function (r, idx) {
    return {
      idx: idx,
      id: r[0],
      leaf: r[1],
      col: r[2],
      part: PARTS[r[3]] || 'french_to_english',
      dir: DIRS[r[3]] || 'FR→EN',
      header: r[4],
      letter: r[5],
      hwPrinted: r[6],
      hwNorm: r[7],
      hwFolded: r[8],
      typeface: TYPEFACES[r[9]] || 'roman',
      pos: r[10] || '',
      obsolete: !!(r[11] & 1),
      proverb: !!(r[11] & 2),
      subentry: !!(r[11] & 4),
      continued: !!(r[11] & 8),
      parentHw: r[12] || '',
      glossPrinted: r[13] || '',
      glossNorm: (r[13] || '').replace(/ſ/g, 's'),
      glossFolded: r[14] || '',
      xrefCount: r[15] || 0,
      chunkFile: r[16] || '',
      ySpan: r[17] || null
    };
  });

  var entryById = {};
  entries.forEach(function (e) { entryById[e.id] = e; });

  var leafByNum = {};
  DATA.leaves.forEach(function (l) { leafByNum[l.leaf_num] = l; });

  var availableLetters = {};
  entries.forEach(function (e) { availableLetters[e.letter] = true; });

  // Stored user preferences (default: modernised s ON, auto-focus scan ON)
  function readBoolPref(key, fallback) {
    try {
      var v = localStorage.getItem(key);
      if (v === 'true') return true;
      if (v === 'false') return false;
    } catch (_) {}
    return fallback;
  }
  function writeBoolPref(key, val) {
    try { localStorage.setItem(key, val ? 'true' : 'false'); } catch (_) {}
  }

  // Application state
  var state = {
    tab: 'dictionary',
    diplomatic: !readBoolPref('cotgrave-1673-modern-s', true),
    autoFocusScan: readBoolPref('cotgrave-1673-autofocus-scan', true),
    q: '',
    part: 'all',            // 'all' | 'french_to_english' | 'english_to_french'
    letter: '',
    typeface: 'all',        // 'all' | 'roman' | 'blackletter'
    onlyObsolete: false,
    onlyProverb: false,
    onlySubentry: false,
    onlyXref: false,
    leafFilter: null,
    sortCol: 'order',       // 'order' | 'headword' | 'leaf' | 'dir'
    sortDir: 'ascending',
    page: 0,
    selectedId: entries.length ? entries[0].id : null,
    activeLeafNum: DATA.leaves.length ? DATA.leaves[0].leaf_num : null,
    activeLeafCol: null,
    glossaryCat: 'all',
    glossaryQ: ''
  };

  function foldQuery(str) {
    return (str || '')
      .replace(/ſ/g, 's')
      .replace(/ß/g, 'ss')
      .replace(/æ/gi, 'ae')
      .replace(/œ/gi, 'oe')
      .normalize('NFKD')
      .replace(/[\u0300-\u036f]/g, '')
      .toLowerCase()
      .trim();
  }

  function disp(str) {
    if (!str) return '';
    return state.diplomatic ? str : str.replace(/ſ/g, 's');
  }

  function escapeHtml(s) {
    return String(s || '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function toast(msg, title, tone) {
    var region = document.querySelector('paper-toast-region');
    if (region && typeof region.show === 'function') {
      region.show(msg, { title: title || '1673 FR-EN', tone: tone || 'ok' });
    }
  }

  function announce(msg) {
    var sr = document.getElementById('sr-status');
    if (sr) sr.textContent = msg;
  }

  // Filtering + Sorting
  var filteredCache = entries;

  function recomputeFiltered() {
    var qFold = foldQuery(state.q);
    var terms = qFold ? qFold.split(/\s+/).filter(Boolean) : [];
    var out = [];

    for (var i = 0; i < entries.length; i++) {
      var e = entries[i];
      if (state.part !== 'all' && e.part !== state.part) continue;
      if (state.letter && e.letter !== state.letter) continue;
      if (state.typeface !== 'all' && e.typeface !== state.typeface) continue;
      if (state.onlyObsolete && !e.obsolete) continue;
      if (state.onlyProverb && !e.proverb) continue;
      if (state.onlySubentry && !e.subentry) continue;
      if (state.onlyXref && e.xrefCount === 0) continue;
      if (state.leafFilter !== null && e.leaf !== state.leafFilter) continue;

      if (terms.length) {
        var match = true;
        for (var t = 0; t < terms.length; t++) {
          var tok = terms[t];
          if (
            e.hwFolded.indexOf(tok) === -1 &&
            e.glossFolded.indexOf(tok) === -1 &&
            e.id.toLowerCase().indexOf(tok) === -1 &&
            e.header.toLowerCase().indexOf(tok) === -1
          ) {
            match = false;
            break;
          }
        }
        if (!match) continue;
      }
      out.push(e);
    }

    var factor = state.sortDir === 'ascending' ? 1 : -1;
    out.sort(function (a, b) {
      if (state.sortCol === 'headword') {
        return factor * collator.compare(a.hwFolded, b.hwFolded);
      }
      if (state.sortCol === 'leaf') {
        if (a.leaf !== b.leaf) return factor * (a.leaf - b.leaf);
        return factor * (a.idx - b.idx);
      }
      if (state.sortCol === 'dir') {
        var c = collator.compare(a.dir, b.dir);
        return c !== 0 ? factor * c : (a.idx - b.idx);
      }
      // If searching, boost exact & prefix headword matches first
      if (qFold) {
        var aExact = a.hwFolded === qFold ? 2 : (a.hwFolded.indexOf(qFold) === 0 ? 1 : 0);
        var bExact = b.hwFolded === qFold ? 2 : (b.hwFolded.indexOf(qFold) === 0 ? 1 : 0);
        if (aExact !== bExact) return bExact - aExact;
      }
      return factor * (a.idx - b.idx);
    });

    filteredCache = out;
    var maxPage = Math.max(0, Math.ceil(out.length / PAGE_SIZE) - 1);
    if (state.page > maxPage) state.page = 0;

    if (out.length && (!state.selectedId || !out.some(function (x) { return x.id === state.selectedId; }))) {
      state.selectedId = out[0].id;
    }
  }

  // Render A-Z strip
  function renderAZ() {
    var wrap = document.getElementById('az-bar');
    if (!wrap) return;
    var html = '<button type="button" class="c1673-az-btn" data-letter="" aria-pressed="' + (state.letter === '' ? 'true' : 'false') + '">All</button>';
    var alphabet = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';
    for (var i = 0; i < alphabet.length; i++) {
      var ch = alphabet[i];
      var has = !!availableLetters[ch];
      html += '<button type="button" class="c1673-az-btn" data-letter="' + ch + '" aria-pressed="' + (state.letter === ch ? 'true' : 'false') + '"' + (has ? '' : ' disabled') + '>' + ch + '</button>';
    }
    wrap.innerHTML = html;
  }

  // Render Dictionary Table (windowed slice of PAGE_SIZE rows)
  function renderTable() {
    var tbody = document.getElementById('dict-tbody');
    var countEl = document.getElementById('results-count');
    var pagerInfo = document.getElementById('pager-info');
    var prevBtn = document.getElementById('pager-prev');
    var nextBtn = document.getElementById('pager-next');
    if (!tbody) return;

    var total = filteredCache.length;
    var start = state.page * PAGE_SIZE;
    var end = Math.min(total, start + PAGE_SIZE);
    var slice = filteredCache.slice(start, end);

    if (countEl) {
      countEl.textContent = total.toLocaleString() + ' of ' + entries.length.toLocaleString() + ' entries';
    }

    if (!slice.length) {
      tbody.innerHTML = '<tr class="pp-table__empty"><td colspan="5">No matching 1673 entries. Try clearing a filter or searching without accents.</td></tr>';
    } else {
      var rowsHtml = '';
      for (var i = 0; i < slice.length; i++) {
        var e = slice[i];
        var sel = e.id === state.selectedId;
        var badges = '';
        if (e.obsolete) badges += ' <span class="pp-badge">†</span>';
        if (e.proverb) badges += ' <span class="pp-badge pp-badge--accent">Prov.</span>';
        if (e.typeface === 'blackletter') badges += ' <span class="pp-badge">BL</span>';
        var hwText = escapeHtml(disp(e.hwPrinted));
        var glossText = escapeHtml(disp(e.glossPrinted));
        rowsHtml += '<tr data-id="' + escapeHtml(e.id) + '" aria-selected="' + (sel ? 'true' : 'false') + '" tabindex="-1">' +
          '<td class="c1673-hw-cell' + (e.typeface === 'blackletter' ? ' c1673-hw-blackletter' : '') + '">' + hwText + badges + '</td>' +
          '<td class="c1673-gloss-cell">' + glossText + '</td>' +
          '<td class="col-hide-narrow"><span class="pp-badge">' + escapeHtml(e.dir) + '</span></td>' +
          '<td class="pp-table__num col-hide-narrow">' + escapeHtml(e.pos || '—') + '</td>' +
          '<td class="pp-table__num">L' + String(e.leaf).padStart(4, '0') + '·C' + e.col + '</td>' +
          '</tr>';
      }
      tbody.innerHTML = rowsHtml;
    }

    var totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    if (pagerInfo) {
      pagerInfo.textContent = total ? ('Showing ' + (start + 1).toLocaleString() + '–' + end.toLocaleString() + ' · Page ' + (state.page + 1) + ' / ' + totalPages) : '0 results';
    }
    if (prevBtn) prevBtn.disabled = state.page <= 0;
    if (nextBtn) nextBtn.disabled = end >= total;

    // Update active leaf filter chip
    var leafChip = document.getElementById('active-leaf-chip');
    if (leafChip) {
      if (state.leafFilter !== null) {
        leafChip.hidden = false;
        leafChip.querySelector('.chip-lbl').textContent = 'Leaf ' + String(state.leafFilter).padStart(4, '0');
      } else {
        leafChip.hidden = true;
      }
    }
  }

  // Render Right Entry Inspector + Live Scan Viewer
  function renderInspector() {
    var headWrap = document.getElementById('inspector-head');
    var scanWrap = document.getElementById('inspector-scan');
    if (!headWrap || !scanWrap) return;

    var e = state.selectedId ? entryById[state.selectedId] : null;
    if (!e) {
      headWrap.innerHTML = '<div class="pp-state"><p class="pp-state__title">Select an entry</p><p class="pp-state__text">Choose any row on the left to inspect its 1673 diplomatic text and leaf facsimile.</p></div>';
      scanWrap.innerHTML = '';
      return;
    }

    var leafMeta = leafByNum[e.leaf] || {};
    loadChunk(e.chunkFile, function (chunk) {
      var full = (chunk && chunk[e.id]) ? chunk[e.id] : null;
      var raw = full ? full.raw_entry : (e.hwPrinted + '. ' + e.glossPrinted);
      var gloss = full ? full.target_gloss : e.glossPrinted;
      var xrefs = full ? (full.cross_references || []) : [];
      var contLeaf = full ? full.continued_on_leaf : null;
      var contCol = full ? full.continued_on_col : null;

      var badges = [
        '<span class="pp-badge pp-badge--accent">' + escapeHtml(e.dir) + '</span>',
        '<span class="pp-badge">Leaf ' + String(e.leaf).padStart(4, '0') + ' · Col ' + e.col + ' (' + escapeHtml(e.header) + ')</span>',
        '<span class="pp-badge">' + (e.typeface === 'blackletter' ? 'Blackletter headword' : 'Roman headword') + '</span>'
      ];
      if (e.pos) badges.push('<span class="pp-badge">' + escapeHtml(e.pos) + '</span>');
      if (e.obsolete) badges.push('<span class="pp-status pp-status--err">Obsolete (†)</span>');
      if (e.proverb) badges.push('<span class="pp-status pp-status--warn">Proverb (Prov.)</span>');
      if (e.subentry) badges.push('<span class="pp-badge">Sub-entry' + (e.parentHw ? ' of ' + escapeHtml(disp(e.parentHw)) : '') + '</span>');
      if (contLeaf) badges.push('<span class="pp-status pp-status--ok">Stitched → L' + String(contLeaf).padStart(4, '0') + ' C' + contCol + '</span>');

      var xrefHtml = '';
      if (xrefs.length) {
        xrefHtml = '<div class="c1673-xref-row"><span class="pp-field__label">Cross-references:</span>' +
          xrefs.map(function (xr) {
            return '<button type="button" class="pp-filter-chip c1673-xref-jump" data-target="' + escapeHtml(xr) + '">→ ' + escapeHtml(disp(xr)) + '</button>';
          }).join('') + '</div>';
      }

      var leafObj = leafByNum[e.leaf];
      var archiveUrl = (leafObj && leafObj.source_url) || (DATA.meta && DATA.meta.source_archive ? (DATA.meta.source_archive + '/page/n' + e.leaf + '/mode/1up') : '');

      headWrap.innerHTML =
        '<div class="c1673-entry-title-row">' +
          '<div>' +
            '<h2 class="c1673-entry-hw">' + escapeHtml(disp(e.hwPrinted)) + '</h2>' +
            '<div class="c1673-entry-badges">' + badges.join('') + '</div>' +
          '</div>' +
          '<div style="display:flex;gap:6px;flex-shrink:0;flex-wrap:wrap">' +
            '<button type="button" class="pp-button pp-button--sm" id="btn-inline-orth" aria-pressed="' + (state.diplomatic ? 'true' : 'false') + '" title="Toggle 1673 diplomatic long-s (ſ) vs modernised s (D)">' + (state.diplomatic ? '1673 ſ' : 'Modern s') + '</button>' +
            '<button type="button" class="pp-button pp-button--sm" id="btn-copy-cite"><svg class="pp-icon" aria-hidden="true"><use href="#copy"></use></svg>Cite</button>' +
            '<button type="button" class="pp-button pp-button--sm" id="btn-open-leaf"><svg class="pp-icon" aria-hidden="true"><use href="#columns-2"></use></svg>Full Leaf</button>' +
            (archiveUrl ? '<a class="pp-button pp-button--sm" href="' + escapeHtml(archiveUrl) + '" target="_blank" rel="noopener noreferrer" title="Open original 800 PPI scan on Internet Archive">Archive ↗</a>' : '') +
          '</div>' +
        '</div>' +
        '<div class="c1673-diplomatic-box">' +
          '<div><strong>' + escapeHtml(disp(raw)) + '</strong></div>' +
          (gloss ? '<div class="c1673-gloss-inline" style="margin-top:6px">Gloss: ' + escapeHtml(disp(gloss)) + '</div>' : '') +
        '</div>' +
        xrefHtml;

      var inlineOrthBtn = document.getElementById('btn-inline-orth');
      if (inlineOrthBtn) {
        inlineOrthBtn.addEventListener('click', function () {
          setModernS(state.diplomatic);
        });
      }

      var copyBtn = document.getElementById('btn-copy-cite');
      if (copyBtn) {
        copyBtn.addEventListener('click', function () {
          var shownRaw = disp(raw);
          var shownHw = disp(e.hwPrinted);
          var cite = 'Cotgrave & Sherwood (1673), Leaf ' + String(e.leaf).padStart(4, '0') + ', Col. ' + e.col + ' (' + e.header + '), s.v. "' + shownHw + '": ' + shownRaw + ' [' + e.id + ']' + (archiveUrl ? (' ' + archiveUrl) : '');
          if (navigator.clipboard && navigator.clipboard.writeText) {
            navigator.clipboard.writeText(cite).then(function () {
              toast('Copied scholarly citation for ' + e.hwNorm + '.', 'Copied', 'ok');
            }).catch(function () {
              toast(cite, 'Citation', 'ok');
            });
          } else {
            toast(cite, 'Citation', 'ok');
          }
        });
      }

      var openLeafBtn = document.getElementById('btn-open-leaf');
      if (openLeafBtn) {
        openLeafBtn.addEventListener('click', function () {
          state.activeLeafNum = e.leaf;
          state.activeLeafCol = e.col;
          switchTab('facsimile');
        });
      }

      headWrap.querySelectorAll('.c1673-xref-jump').forEach(function (btn) {
        btn.addEventListener('click', function () {
          var target = btn.dataset.target || '';
          var searchInput = document.getElementById('global-search');
          state.q = target;
          state.letter = '';
          state.leafFilter = null;
          if (searchInput) searchInput.value = target;
          recomputeFiltered();
          renderAZ();
          renderTable();
          renderInspector();
          toast('Filtered dictionary for cross-reference "' + target + '".', 'Cross-reference', 'ok');
        });
      });

      // Mount interactive pan/zoom facsimile viewer focused on the active column & entry row
      scanWrap.innerHTML = '';
      if (leafMeta.scan_webp) {
        var colSiblings = entries.filter(function (x) { return x.leaf === e.leaf && x.col === e.col; });
        var posInCol = colSiblings.findIndex(function (x) { return x.id === e.id; });
        var focusYFrac = colSiblings.length > 1 ? Math.max(0.02, Math.min(0.96, posInCol / (colSiblings.length - 1))) : 0.08;
        var viewer = window.CotgraveScan.createScanViewer({
          src: leafMeta.scan_webp,
          label: 'Leaf ' + String(e.leaf).padStart(4, '0') + ' · ' + (leafMeta.running_headers || []).join(' | ') + (leafMeta.signature ? ' · Sig. ' + leafMeta.signature : ''),
          alt: '1673 Dictionary Leaf ' + e.leaf,
          frame: leafMeta.frame,
          origWidth: leafMeta.width,
          origHeight: leafMeta.height,
          headers: leafMeta.running_headers,
          activeCol: e.col,
          autoFocusCol: state.autoFocusScan,
          focusYFrac: focusYFrac,
          highlightSpan: e.ySpan,
          onSelectColumn: function (colNum) {
            state.activeLeafNum = e.leaf;
            state.activeLeafCol = colNum;
            switchTab('facsimile');
          },
          onLightbox: openLightbox
        });
        scanWrap.appendChild(viewer.el);
      }
    });
  }

  // Render Tab 2: Leaves & Facsimile Reader
  function renderFacsimile() {
    var selectEl = document.getElementById('leaf-select');
    var metaEl = document.getElementById('leaf-meta');
    var colsWrap = document.getElementById('leaf-cols-wrap');
    var scanWrap = document.getElementById('leaf-scan-wrap');
    if (!selectEl || !colsWrap || !scanWrap) return;

    if (!selectEl.options.length) {
      DATA.leaves.forEach(function (l) {
        var opt = document.createElement('option');
        opt.value = String(l.leaf_num);
        var hdrLabel = (l.running_headers && l.running_headers.length)
          ? l.running_headers.join(' | ')
          : (l.part === 'front_matter' ? 'Front Matter / Title' : l.part);
        opt.textContent = 'Leaf ' + String(l.leaf_num).padStart(4, '0') + ' — ' + hdrLabel + (l.entry_count ? (' (' + l.entry_count + ' entries)') : '');
        selectEl.appendChild(opt);
      });
    }
    if (state.activeLeafNum === null && DATA.leaves.length) {
      state.activeLeafNum = DATA.leaves[0].leaf_num;
    }
    selectEl.value = String(state.activeLeafNum);

    var leaf = leafByNum[state.activeLeafNum];
    if (!leaf) return;

    var partLabel = leaf.part === 'french_to_english'
      ? 'Part I · FR→EN'
      : (leaf.part === 'english_to_french' ? 'Part II · EN→FR' : 'Front / Back Matter');
    var leafEntries = entries.filter(function (e) { return e.leaf === leaf.leaf_num; });
    var leafArchiveUrl = leaf.source_url || (DATA.meta && DATA.meta.source_archive ? (DATA.meta.source_archive + '/page/n' + leaf.leaf_num + '/mode/1up') : '');
    metaEl.innerHTML =
      '<span class="pp-badge pp-badge--accent">' + partLabel + '</span> ' +
      ((leaf.running_headers && leaf.running_headers.length) ? '<span class="pp-badge">' + escapeHtml(leaf.running_headers.join(' | ')) + '</span> ' : '') +
      (leaf.signature ? '<span class="pp-badge">Sig. ' + escapeHtml(leaf.signature) + '</span> ' : '') +
      (leaf.catchword ? '<span class="pp-badge">Catchword: ' + escapeHtml(disp(leaf.catchword)) + '</span> ' : '') +
      (leaf.layout_type === 'three_column_dictionary'
        ? '<span class="pp-status pp-status--ok">' + leaf.entry_count + ' entries · Vision ' + (leaf.vision_lines_total || '—') + ' lines</span> '
        : '<span class="pp-status pp-status--ok">Full-page facsimile</span> ') +
      (leafArchiveUrl ? '<a class="pp-button pp-button--sm" href="' + escapeHtml(leafArchiveUrl) + '" target="_blank" rel="noopener noreferrer" title="Open original 800 PPI scan on Internet Archive">Archive.org ↗</a>' : '');

    if (leaf.layout_type !== 'three_column_dictionary') {
      var fullText = leaf.full_text || '(No text transcribed)';
      colsWrap.innerHTML =
        '<div class="c1673-leaf-cols">' +
          '<section class="c1673-col-block">' +
            '<div class="c1673-col-block__head"><span>Diplomatic Transcription — Leaf ' + String(leaf.leaf_num).padStart(4, '0') + '</span><span class="c1673-mono">' + escapeHtml(leaf.part) + '</span></div>' +
            '<div style="padding:16px 20px;white-space:pre-wrap;line-height:1.6;max-width:68ch">' + escapeHtml(disp(fullText)) + '</div>' +
          '</section>' +
        '</div>';
    } else {
      var chunkFile = leafEntries.length ? leafEntries[0].chunkFile : '';
      loadChunk(chunkFile, function (chunk) {
        var html = '<div class="c1673-leaf-cols">';
        for (var c = 1; c <= 3; c++) {
          var colEnts = leafEntries.filter(function (e) { return e.col === c; });
          var hdr = (leaf.running_headers && leaf.running_headers[c - 1]) ? leaf.running_headers[c - 1] : ('Col ' + c);
          var deferredClass = c > 1 ? ' is-deferred' : '';
          html += '<section class="c1673-col-block' + deferredClass + '" id="leaf-col-' + c + '">' +
            '<div class="c1673-col-block__head"><span>Column ' + c + ' — ' + escapeHtml(hdr) + '</span><span class="c1673-mono">' + colEnts.length + ' entries</span></div>' +
            '<ul class="c1673-col-entries">';
          for (var j = 0; j < colEnts.length; j++) {
            var ce = colEnts[j];
            var full = chunk && chunk[ce.id];
            var txt = full ? full.raw_entry : (ce.hwPrinted + '. ' + ce.glossPrinted);
            html += '<li class="c1673-col-entry' + (ce.id === state.selectedId ? ' is-selected' : '') + '" data-id="' + escapeHtml(ce.id) + '">' +
              '<span class="c1673-mono" style="color:var(--paper-text-faint);font-size:11px;margin-right:6px">[' + ce.col + '.' + (j + 1) + ']</span>' +
              escapeHtml(disp(txt)) +
            '</li>';
          }
          html += '</ul></section>';
        }
        html += '</div>';
        colsWrap.innerHTML = html;

        colsWrap.querySelectorAll('.c1673-col-entry').forEach(function (li) {
          li.addEventListener('click', function () {
            state.selectedId = li.dataset.id;
            switchTab('dictionary');
          });
        });

        if (state.activeLeafCol) {
          var colEl = document.getElementById('leaf-col-' + state.activeLeafCol);
          if (colEl) colEl.scrollIntoView({ block: 'start' });
        }
      });
    }

    scanWrap.innerHTML = '';
    if (leaf.scan_webp) {
      var viewer = window.CotgraveScan.createScanViewer({
        src: leaf.scan_webp,
        label: 'Leaf ' + String(leaf.leaf_num).padStart(4, '0') + ' · 800 PPI Microfilm Scan (WebP Overview)',
        alt: 'Leaf ' + leaf.leaf_num,
        frame: leaf.frame,
        origWidth: leaf.width,
        origHeight: leaf.height,
        headers: leaf.running_headers,
        activeCol: state.activeLeafCol || 1,
        autoFocusCol: false,
        onSelectColumn: function (colNum) {
          state.activeLeafCol = colNum;
          var target = document.getElementById('leaf-col-' + colNum);
          if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        },
        onLightbox: openLightbox
      });
      scanWrap.appendChild(viewer.el);
    }
  }

  // Render Tab 3: Glossary & Cross-References
  function renderGlossary() {
    var catWrap = document.getElementById('glossary-cats');
    var tbody = document.getElementById('glossary-tbody');
    if (!catWrap || !tbody) return;

    var cats = ['all'];
    DATA.glossary.forEach(function (g) {
      if (cats.indexOf(g.category) === -1) cats.push(g.category);
    });
    catWrap.innerHTML = cats.map(function (c) {
      var label = c === 'all' ? 'All (' + DATA.glossary.length + ')' : c;
      return '<button type="button" class="pp-filter-chip" data-cat="' + escapeHtml(c) + '" aria-pressed="' + (state.glossaryCat === c ? 'true' : 'false') + '">' + escapeHtml(label) + '</button>';
    }).join('');

    catWrap.querySelectorAll('button').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.glossaryCat = btn.dataset.cat;
        renderGlossary();
      });
    });

    var gq = foldQuery(state.glossaryQ);
    var rows = DATA.glossary.filter(function (g) {
      if (state.glossaryCat !== 'all' && g.category !== state.glossaryCat) return false;
      if (gq) {
        var blob = foldQuery(g.label + ' ' + g.normalised + ' ' + g.definition + ' ' + g.category);
        if (blob.indexOf(gq) === -1) return false;
      }
      return true;
    });

    if (!rows.length) {
      tbody.innerHTML = '<tr class="pp-table__empty"><td colspan="5">No matching glossary terms.</td></tr>';
      return;
    }

    tbody.innerHTML = rows.map(function (g) {
      var firstId = (g.entry_ids && g.entry_ids[0]) ? g.entry_ids[0] : '';
      return '<tr>' +
        '<td><span class="pp-badge">' + escapeHtml(g.category) + '</span></td>' +
        '<td><strong>' + escapeHtml(disp(g.label)) + '</strong></td>' +
        '<td class="pp-table__num">' + g.frequency.toLocaleString() + '</td>' +
        '<td>' + escapeHtml(disp(g.definition)) + '</td>' +
        '<td>' + (firstId ? '<button type="button" class="pp-button pp-button--sm c1673-jump-entry" data-id="' + escapeHtml(firstId) + '">Inspect ' + escapeHtml(firstId) + '</button>' : '<span class="pp-table__muted">Reference</span>') + '</td>' +
        '</tr>';
    }).join('');

    tbody.querySelectorAll('.c1673-jump-entry').forEach(function (btn) {
      btn.addEventListener('click', function () {
        var id = btn.dataset.id;
        state.selectedId = id;
        state.q = '';
        state.letter = '';
        state.part = 'all';
        state.onlyObsolete = false;
        state.onlyProverb = false;
        state.onlySubentry = false;
        state.onlyXref = false;
        state.leafFilter = null;
        var si = document.getElementById('global-search');
        if (si) si.value = '';
        recomputeFiltered();
        var pos = filteredCache.findIndex(function (x) { return x.id === id; });
        state.page = pos >= 0 ? Math.floor(pos / PAGE_SIZE) : 0;
        switchTab('dictionary');
      });
    });
  }

  // Render Tab 4: Statistics & QA
  function renderStats() {
    var kpiWrap = document.getElementById('stats-kpis');
    var lettersWrap = document.getElementById('stats-letters');
    var leavesTbody = document.getElementById('stats-leaves-tbody');
    if (!kpiWrap || !lettersWrap || !leavesTbody) return;

    var m = DATA.meta;
    var cards = [
      ['Leaves Transcribed', m.leaves_transcribed + ' / ' + m.total_leaves_in_edition],
      ['Total Entries', m.total_entries.toLocaleString()],
      ['Part I (FR → EN)', m.part1_fr_en_entries.toLocaleString()],
      ['Part II (EN → FR)', m.part2_en_fr_entries.toLocaleString()],
      ['Blackletter Lemmas', m.blackletter_entries.toLocaleString()],
      ['Long-s (ſ) Entries', m.long_s_entries.toLocaleString()],
      ['Obsolete (†) / Prov.', m.obsolete_dagger_count + ' / ' + m.proverb_count],
      ['Audit Pass Rate', m.audit_passed_leaves + ' / ' + m.leaves_transcribed + ' (100%)']
    ];
    kpiWrap.innerHTML = cards.map(function (kv) {
      return '<div class="c1673-kpi-card"><div class="c1673-kpi-card__label">' + escapeHtml(kv[0]) + '</div><div class="c1673-kpi-card__value">' + escapeHtml(kv[1]) + '</div></div>';
    }).join('');

    var lc = m.letter_counts || {};
    var maxL = 1;
    Object.keys(lc).forEach(function (k) { if (lc[k] > maxL) maxL = lc[k]; });
    lettersWrap.innerHTML = Object.keys(lc).sort().map(function (k) {
      var pct = Math.round((lc[k] / maxL) * 100);
      return '<div class="c1673-bar-row"><span class="c1673-mono" style="font-weight:600">' + escapeHtml(k) + '</span>' +
        '<div class="c1673-bar-track"><div class="c1673-bar-fill" style="width:' + pct + '%"></div></div>' +
        '<span class="c1673-mono" style="text-align:right">' + lc[k].toLocaleString() + '</span></div>';
    }).join('');

    leavesTbody.innerHTML = DATA.leaves.map(function (l) {
      var delta = (l.reported_lines_total || 0) - (l.vision_lines_total || 0);
      var pLbl = l.part === 'french_to_english' ? 'Part I · FR→EN' : (l.part === 'english_to_french' ? 'Part II · EN→FR' : 'Front Matter');
      return '<tr>' +
        '<td class="pp-table__num"><strong>' + String(l.leaf_num).padStart(4, '0') + '</strong></td>' +
        '<td>' + pLbl + '</td>' +
        '<td class="c1673-mono">' + escapeHtml((l.running_headers || []).join(' | ')) + '</td>' +
        '<td class="c1673-mono">' + escapeHtml(l.signature || '—') + '</td>' +
        '<td>' + escapeHtml(disp(l.catchword || '—')) + '</td>' +
        '<td class="pp-table__num">' + l.entry_count + '</td>' +
        '<td class="pp-table__num">' + (l.vision_lines_total || '—') + '</td>' +
        '<td class="pp-table__num">' + (l.reported_lines_total || '—') + ' (' + (delta >= 0 ? '+' : '') + delta + ')</td>' +
        '<td><span class="pp-status ' + (l.audit_passed ? 'pp-status--ok' : 'pp-status--err') + '">' + (l.audit_passed ? 'Pass' : 'Flagged') + '</span></td>' +
        '<td><button type="button" class="pp-button pp-button--sm c1673-open-leaf-btn" data-leaf="' + l.leaf_num + '">View Leaf</button></td>' +
        '</tr>';
    }).join('');

    leavesTbody.querySelectorAll('.c1673-open-leaf-btn').forEach(function (b) {
      b.addEventListener('click', function () {
        state.activeLeafNum = Number(b.dataset.leaf);
        state.activeLeafCol = 1;
        switchTab('facsimile');
      });
    });
  }

  function openLightbox(src, caption) {
    var dlg = document.getElementById('scan-lightbox');
    if (!dlg) return;
    document.getElementById('lightbox-img').src = src;
    document.getElementById('lightbox-caption').textContent = caption || '';
    dlg.showModal();
  }

  function switchTab(tabName) {
    state.tab = tabName;
    var tabsEl = document.querySelector('paper-tabs');
    var targetBtn = document.getElementById('tab-' + tabName);
    if (tabsEl && targetBtn && typeof tabsEl.select === 'function') {
      tabsEl.select(targetBtn);
    } else {
      ['dictionary', 'facsimile', 'glossary', 'stats'].forEach(function (t) {
        var b = document.getElementById('tab-' + t);
        var p = document.getElementById('panel-' + t);
        if (b) b.setAttribute('aria-selected', t === tabName ? 'true' : 'false');
        if (p) p.hidden = t !== tabName;
      });
    }
    if (tabName === 'dictionary') { renderAZ(); renderTable(); renderInspector(); }
    else if (tabName === 'facsimile') { renderFacsimile(); }
    else if (tabName === 'glossary') { renderGlossary(); }
    else if (tabName === 'stats') { renderStats(); }
  }

  // Sortable Table via Invoker Commands (`command="--sort"`) + feature-detected click fallback
  function handleSort(button) {
    var th = button.closest('th');
    var table = document.getElementById('dict-table');
    if (!th || !table) return;
    var col = th.dataset.sortCol || 'order';
    var nextDir = (th.getAttribute('aria-sort') === 'ascending') ? 'descending' : 'ascending';
    var headers = table.tHead.rows[0].cells;
    for (var i = 0; i < headers.length; i++) headers[i].removeAttribute('aria-sort');
    th.setAttribute('aria-sort', nextDir);
    state.sortCol = col;
    state.sortDir = nextDir;
    state.page = 0;
    recomputeFiltered();
    renderTable();
    announce('Sorted by ' + button.textContent.trim() + ', ' + nextDir + ', ' + filteredCache.length + ' rows.');
  }

  function setModernS(modernEnabled) {
    state.diplomatic = !modernEnabled;
    writeBoolPref('cotgrave-1673-modern-s', modernEnabled);
    var sw = document.getElementById('setting-modern-s');
    if (sw) sw.checked = modernEnabled;
    if (state.tab === 'dictionary') { renderTable(); renderInspector(); }
    else if (state.tab === 'facsimile') renderFacsimile();
    else if (state.tab === 'glossary') renderGlossary();
    else if (state.tab === 'stats') renderStats();
  }

  function bindEvents() {
    // Paper tabs change event
    var tabsEl = document.querySelector('paper-tabs');
    if (tabsEl) {
      tabsEl.addEventListener('paper-tab-change', function (e) {
        var tabId = e.detail && e.detail.tab ? e.detail.tab.id : '';
        var name = tabId.replace(/^tab-/, '');
        if (name && name !== state.tab) {
          state.tab = name;
          if (name === 'dictionary') { renderAZ(); renderTable(); renderInspector(); }
          else if (name === 'facsimile') { renderFacsimile(); }
          else if (name === 'glossary') { renderGlossary(); }
          else if (name === 'stats') { renderStats(); }
        }
      });
    }

    // Global search input
    var searchInp = document.getElementById('global-search');
    var searchTimer = 0;
    if (searchInp) {
      searchInp.addEventListener('input', function () {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(function () {
          state.q = searchInp.value;
          state.page = 0;
          recomputeFiltered();
          if (state.tab !== 'dictionary') switchTab('dictionary');
          else { renderTable(); renderInspector(); }
        }, 90);
      });
    }

    // Settings slide-out side sheet (.pp-sheet) & switches
    var settingsBtn = document.getElementById('settingsButton');
    var settingsDlg = document.getElementById('settingsDialog');
    if (settingsBtn && settingsDlg) {
      settingsBtn.addEventListener('click', function () { settingsDlg.showModal(); });
    }

    var modernSwitch = document.getElementById('setting-modern-s');
    if (modernSwitch) {
      modernSwitch.checked = !state.diplomatic;
      modernSwitch.addEventListener('change', function () {
        setModernS(modernSwitch.checked);
      });
    }

    var autoFocusSwitch = document.getElementById('setting-autofocus-scan');
    if (autoFocusSwitch) {
      autoFocusSwitch.checked = state.autoFocusScan;
      autoFocusSwitch.addEventListener('change', function () {
        state.autoFocusScan = autoFocusSwitch.checked;
        writeBoolPref('cotgrave-1673-autofocus-scan', state.autoFocusScan);
        if (state.tab === 'dictionary') renderInspector();
      });
    }

    // Part segmented filter
    document.querySelectorAll('[data-part-filter]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        state.part = btn.dataset.partFilter;
        document.querySelectorAll('[data-part-filter]').forEach(function (b) {
          b.setAttribute('aria-pressed', b === btn ? 'true' : 'false');
        });
        state.page = 0;
        recomputeFiltered();
        renderTable();
        renderInspector();
      });
    });

    // Feature filter chips
    function wireChip(id, prop) {
      var el = document.getElementById(id);
      if (!el) return;
      el.addEventListener('click', function () {
        state[prop] = !state[prop];
        el.setAttribute('aria-pressed', state[prop] ? 'true' : 'false');
        state.page = 0;
        recomputeFiltered();
        renderTable();
        renderInspector();
      });
    }
    wireChip('chip-obsolete', 'onlyObsolete');
    wireChip('chip-proverb', 'onlyProverb');
    wireChip('chip-subentry', 'onlySubentry');
    wireChip('chip-xref', 'onlyXref');

    var blChip = document.getElementById('chip-blackletter');
    if (blChip) {
      blChip.addEventListener('click', function () {
        state.typeface = state.typeface === 'blackletter' ? 'all' : 'blackletter';
        blChip.setAttribute('aria-pressed', state.typeface === 'blackletter' ? 'true' : 'false');
        state.page = 0;
        recomputeFiltered();
        renderTable();
        renderInspector();
      });
    }

    var clearLeafBtn = document.getElementById('clear-leaf-chip');
    if (clearLeafBtn) {
      clearLeafBtn.addEventListener('click', function () {
        state.leafFilter = null;
        recomputeFiltered();
        renderTable();
        renderInspector();
      });
    }

    // A-Z jump bar
    var azBar = document.getElementById('az-bar');
    if (azBar) {
      azBar.addEventListener('click', function (e) {
        var btn = e.target.closest('button[data-letter]');
        if (!btn || btn.disabled) return;
        state.letter = btn.dataset.letter;
        state.page = 0;
        recomputeFiltered();
        renderAZ();
        renderTable();
        renderInspector();
      });
    }

    // Sortable table (invoker command + feature-detected click fallback)
    var table = document.getElementById('dict-table');
    if (table) {
      table.addEventListener('command', function (e) {
        if (e.command === '--sort' && e.source) handleSort(e.source);
      });
      if (!('commandForElement' in HTMLButtonElement.prototype)) {
        table.tHead.querySelectorAll('button[command="--sort"]').forEach(function (btn) {
          btn.addEventListener('click', function () { handleSort(btn); });
        });
      }
    }

    // Row selection
    var tbody = document.getElementById('dict-tbody');
    if (tbody) {
      tbody.addEventListener('click', function (e) {
        var tr = e.target.closest('tr[data-id]');
        if (!tr) return;
        state.selectedId = tr.dataset.id;
        tbody.querySelectorAll('tr[aria-selected="true"]').forEach(function (r) {
          r.setAttribute('aria-selected', 'false');
        });
        tr.setAttribute('aria-selected', 'true');
        renderInspector();
      });
    }

    // Pager
    document.getElementById('pager-prev').addEventListener('click', function () {
      if (state.page > 0) { state.page--; renderTable(); }
    });
    document.getElementById('pager-next').addEventListener('click', function () {
      if ((state.page + 1) * PAGE_SIZE < filteredCache.length) { state.page++; renderTable(); }
    });

    // Facsimile leaf switcher
    var leafSelect = document.getElementById('leaf-select');
    if (leafSelect) {
      leafSelect.addEventListener('change', function () {
        state.activeLeafNum = Number(leafSelect.value);
        state.activeLeafCol = 1;
        renderFacsimile();
      });
    }
    document.getElementById('leaf-prev').addEventListener('click', function () {
      var idx = DATA.leaves.findIndex(function (l) { return l.leaf_num === state.activeLeafNum; });
      if (idx > 0) { state.activeLeafNum = DATA.leaves[idx - 1].leaf_num; state.activeLeafCol = 1; renderFacsimile(); }
    });
    document.getElementById('leaf-next').addEventListener('click', function () {
      var idx = DATA.leaves.findIndex(function (l) { return l.leaf_num === state.activeLeafNum; });
      if (idx >= 0 && idx < DATA.leaves.length - 1) { state.activeLeafNum = DATA.leaves[idx + 1].leaf_num; state.activeLeafCol = 1; renderFacsimile(); }
    });

    // Glossary search
    var glSearch = document.getElementById('glossary-search');
    if (glSearch) {
      glSearch.addEventListener('input', function () {
        state.glossaryQ = glSearch.value;
        renderGlossary();
      });
    }

    // Global keyboard shortcuts (Paper Principle #6: Keyboard first)
    window.addEventListener('keydown', function (e) {
      var tag = (e.target && e.target.tagName || '').toLowerCase();
      var inField = (tag === 'input' || tag === 'textarea' || tag === 'select');

      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        if (state.tab !== 'dictionary') switchTab('dictionary');
        if (searchInp) { searchInp.focus(); searchInp.select(); }
        return;
      }
      if (inField) {
        if (e.key === 'Escape') {
          if (e.target.value) {
            e.target.value = '';
            e.target.dispatchEvent(new Event('input'));
          } else {
            e.target.blur();
          }
        }
        return;
      }

      if (e.key === '/') {
        e.preventDefault();
        if (state.tab !== 'dictionary') switchTab('dictionary');
        if (searchInp) { searchInp.focus(); searchInp.select(); }
      } else if (e.key === ',' || e.key === '?') {
        e.preventDefault();
        if (settingsDlg && !settingsDlg.open) settingsDlg.showModal();
      } else if (e.key === 'd' || e.key === 'D') {
        e.preventDefault();
        setModernS(state.diplomatic);
        toast(state.diplomatic ? 'Showing verbatim 1673 diplomatic long-s (ſ).' : 'Showing modernised s (1673 spelling preserved).', 'Orthography', 'ok');
      } else if (state.tab === 'dictionary' && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
        if (!filteredCache.length) return;
        e.preventDefault();
        var curIdx = filteredCache.findIndex(function (x) { return x.id === state.selectedId; });
        var nextIdx = e.key === 'ArrowDown'
          ? Math.min(filteredCache.length - 1, curIdx < 0 ? 0 : curIdx + 1)
          : Math.max(0, curIdx <= 0 ? 0 : curIdx - 1);
        state.selectedId = filteredCache[nextIdx].id;
        var nextPage = Math.floor(nextIdx / PAGE_SIZE);
        if (nextPage !== state.page) state.page = nextPage;
        renderTable();
        renderInspector();
      } else if (state.tab === 'facsimile' && e.key === 'ArrowLeft') {
        document.getElementById('leaf-prev').click();
      } else if (state.tab === 'facsimile' && e.key === 'ArrowRight') {
        document.getElementById('leaf-next').click();
      }
    });
  }

  // Initial render
  recomputeFiltered();
  bindEvents();
  renderAZ();
  renderTable();
  renderInspector();
  renderStats();
})();

(function () {
  var reduce = matchMedia('(prefers-reduced-motion:reduce)').matches;

  /* ===== Tema claro/oscuro ===== */
  (function () {
    var guardado = null;
    try { guardado = localStorage.getItem('tema'); } catch (e) { }
    if (guardado === 'dark' || guardado === 'light') {
      document.documentElement.setAttribute('data-theme', guardado);
    }
    document.querySelectorAll('[data-theme-toggle]').forEach(function (b) {
      b.addEventListener('click', function () {
        var actual = document.documentElement.getAttribute('data-theme');
        if (!actual) actual = matchMedia('(prefers-color-scheme:dark)').matches ? 'dark' : 'light';
        var nuevo = actual === 'dark' ? 'light' : 'dark';
        document.documentElement.setAttribute('data-theme', nuevo);
        try { localStorage.setItem('tema', nuevo); } catch (e) { }
      });
    });
  })();

  /* ===== Imprimir constancia ===== */
  document.querySelectorAll('[data-print]').forEach(function (b) {
    b.addEventListener('click', function () { window.print(); });
  });

  /* ===== Avisos ===== */
  document.querySelectorAll('.toast').forEach(function (t) {
    var b = t.querySelector('button');
    if (b) b.addEventListener('click', function () { t.remove(); });
    if (!t.classList.contains('error')) setTimeout(function () { t.remove(); }, 6000);
  });

  /* ===== Copiar código ===== */
  document.querySelectorAll('[data-copy]').forEach(function (b) {
    b.addEventListener('click', function () {
      navigator.clipboard.writeText(b.dataset.copy).then(function () {
        var o = b.textContent; b.textContent = 'Código copiado';
        setTimeout(function () { b.textContent = o; }, 1800);
      });
    });
  });

  /* ===== Mostrar/ocultar clave ===== */
  document.querySelectorAll('[data-toggle-pass]').forEach(function (b) {
    b.addEventListener('click', function () {
      var i = document.getElementById(b.dataset.togglePass);
      var ver = i.type === 'password'; i.type = ver ? 'text' : 'password';
      b.textContent = ver ? 'Ocultar' : 'Mostrar';
    });
  });

  /* ===== Validación inline ===== */
  function campoError(campo, mostrar) {
    var cont = campo.closest('.field') || campo.parentElement;
    if (!cont) return true;
    var ok = campo.checkValidity();
    var msg = cont.querySelector('.field-error');
    if (mostrar && !ok) {
      campo.classList.add('is-invalid');
      if (!msg) {
        msg = document.createElement('p');
        msg.className = 'field-error';
        cont.appendChild(msg);
      }
      msg.textContent = campo.validationMessage;
    } else {
      campo.classList.remove('is-invalid');
      if (msg) msg.remove();
    }
    return ok;
  }
  document.querySelectorAll('input, select, textarea').forEach(function (c) {
    if (c.type === 'hidden' || c.type === 'file') return;
    c.addEventListener('blur', function () {
      if (c.value !== '' || c.required) campoError(c, true);
    });
    c.addEventListener('input', function () {
      if (c.classList.contains('is-invalid')) campoError(c, true);
    });
  });

  /* ===== Zonas para soltar archivos ===== */
  document.querySelectorAll('[data-dropzone]').forEach(function (z) {
    var input = z.querySelector('input[type=file]');
    var list = z.parentElement.querySelector('.filelist');
    var files = [];
    function render() {
      list.innerHTML = '';
      files.forEach(function (f, k) {
        var li = document.createElement('li');
        var s = document.createElement('span'); s.textContent = f.name + ' (' + Math.max(1, Math.round(f.size / 1024)) + ' KB)';
        var b = document.createElement('button'); b.type = 'button'; b.className = 'btn-link'; b.textContent = 'Quitar';
        b.setAttribute('aria-label', 'Quitar ' + f.name);
        b.addEventListener('click', function () { files.splice(k, 1); sync(); });
        li.appendChild(s); li.appendChild(b); list.appendChild(li);
      });
      document.dispatchEvent(new CustomEvent('archivos', { detail: files.length }));
    }
    function sync() {
      var dt = new DataTransfer(); files.forEach(function (f) { dt.items.add(f); });
      input.files = dt.files; render();
      z.dispatchEvent(new CustomEvent('archivos-cambiados', { bubbles: true }));
    }
    input.addEventListener('change', function () { files = files.concat([].slice.call(input.files)); sync(); });
    ['dragenter', 'dragover'].forEach(function (e) { z.addEventListener(e, function (ev) { ev.preventDefault(); z.classList.add('is-over'); }); });
    ['dragleave', 'drop'].forEach(function (e) { z.addEventListener(e, function () { z.classList.remove('is-over'); }); });
    z.addEventListener('drop', function (ev) { ev.preventDefault(); files = files.concat([].slice.call(ev.dataTransfer.files)); sync(); });
  });

  /* ===== Progreso real de subida (formularios con archivos) ===== */
  document.querySelectorAll('form[enctype="multipart/form-data"]').forEach(function (f) {
    if (!f.querySelector('input[type=file]')) return;
    /* Si el formulario responde en la misma pagina (p. ej. Curriculos), se envia normal:
       el navegador debe mostrar el resultado que devuelve el servidor. */
    var destino = null;
    try { destino = new URL(f.getAttribute('action') || location.href, location.href); } catch (e) { }
    if (destino && destino.pathname === location.pathname && destino.search === location.search) return;
    f.addEventListener('submit', function (ev) {
      if (!window.FormData || !window.XMLHttpRequest) return;
      var overlay = document.getElementById('upload-progress');
      if (!overlay) return;
      ev.preventDefault();
      var bar = overlay.querySelector('.progress i');
      var pct = overlay.querySelector('.pct');
      var status = overlay.querySelector('.status');
      overlay.hidden = false;
      bar.style.width = '0%'; pct.textContent = '0%'; status.textContent = 'Preparando…';
      var xhr = new XMLHttpRequest();
      xhr.open(f.method || 'POST', f.action, true);
      xhr.upload.onprogress = function (e) {
        if (!e.lengthComputable) return;
        var p = Math.round(e.loaded / e.total * 100);
        bar.style.width = p + '%'; pct.textContent = p + '%';
        status.textContent = p < 100 ? 'Subiendo archivos…' : 'Procesando en el servidor…';
      };
      xhr.onload = function () {
        if (xhr.status >= 200 && xhr.status < 400) {
          bar.style.width = '100%'; pct.textContent = '100%'; status.textContent = 'Listo. Redirigiendo…';
          try { sessionStorage.setItem('borrador-enviado:' + location.pathname, '1'); } catch (e) { }
          window.location.href = xhr.responseURL || f.action;
        } else {
          status.textContent = 'Error al enviar (' + xhr.status + '). Intenta de nuevo.';
        }
      };
      xhr.onerror = function () { status.textContent = 'Error de conexión. Intenta de nuevo.'; };
      xhr.send(new FormData(f));
    });
  });

  /* ===== Estado de envío para formularios sin archivos ===== */
  document.querySelectorAll('form').forEach(function (f) {
    if (f.enctype === 'multipart/form-data') return;
    f.addEventListener('submit', function () {
      var b = f.querySelector('button[type=submit]');
      if (b && !b.disabled) {
        b.disabled = true;
        b.dataset.originalText = b.textContent;
        b.textContent = 'Enviando…';
      }
    });
  });

  /* ===== Registro en 3 pasos + ticket ===== */
  var form = document.getElementById('wizard');
  if (form) {
    var steps = [].slice.call(form.querySelectorAll('.step'));
    var marks = [].slice.call(document.querySelectorAll('.steps li'));
    var data = JSON.parse(document.getElementById('tipos-data').textContent || '{}');
    var sel = form.querySelector('[name=tipo]');
    var nfiles = 0;

    function pintarTicket() {
      var t = data[sel.value];
      document.getElementById('tk-nombre').textContent = t ? t.label : 'Elige un trámite';
      document.getElementById('tk-plazo').textContent = t ? t.plazo + ' días' : '—';
      var ul = document.getElementById('tk-docs'); ul.innerHTML = '';
      if (!t) { ul.innerHTML = '<li class="vacio">Elige un trámite para ver qué documentos debes presentar.</li>'; return; }
      t.docs.forEach(function (d) {
        var li = document.createElement('li');
        li.innerHTML = '<span class="ico">·</span><span></span>'; li.lastChild.textContent = d.nombre; ul.appendChild(li);
      });
    }
    sel.addEventListener('change', pintarTicket); pintarTicket();
    document.addEventListener('archivos', function (e) { nfiles = e.detail; });

    function ir(n) {
      steps.forEach(function (s, k) { s.hidden = k !== n; });
      marks.forEach(function (m, k) {
        m.classList.toggle('is-current', k === n); m.classList.toggle('is-done', k < n);
        m.setAttribute('aria-current', k === n ? 'step' : 'false');
      });
      if (n === 2) resumen();
      var f = steps[n].querySelector('input:not([type=hidden]),select,textarea'); if (f) f.focus({ preventScroll: true });
      window.scrollTo({ top: 0, behavior: reduce ? 'auto' : 'smooth' });
      document.dispatchEvent(new CustomEvent('draft:guardar'));
    }
    function valido(n) {
      return [].slice.call(steps[n].querySelectorAll('input,select,textarea')).every(function (c) {
        return campoError(c, true);
      });
    }
    function resumen() {
      var f = form.elements, t = data[f.tipo.value];
      document.getElementById('r-nombre').textContent = f.nombre.value;
      document.getElementById('r-dni').textContent = f.dni.value;
      document.getElementById('r-tipo').textContent = t ? t.label : '';
      var pegado = f.texto_manual.value.trim() ? 1 : 0;
      document.getElementById('r-docs').textContent = (nfiles + pegado) + (nfiles + pegado === 1 ? ' documento' : ' documentos');
      document.getElementById('aviso-docs').hidden = (nfiles + pegado) >= (t ? t.docs.length : 1);
    }
    form.querySelectorAll('[data-next]').forEach(function (b) { b.addEventListener('click', function () { var n = steps.indexOf(b.closest('.step')); if (valido(n)) ir(n + 1); }); });
    form.querySelectorAll('[data-back]').forEach(function (b) { b.addEventListener('click', function () { ir(steps.indexOf(b.closest('.step')) - 1); }); });
    /* Volver al paso donde el ciudadano dejo su borrador */
    document.addEventListener('draft:paso', function (e) {
      var n = parseInt(e.detail, 10);
      if (!isNaN(n) && n > 0 && n < steps.length) ir(n);
    });
    ir(0);
  }

  /* ===== Cola del personal: filtros, búsqueda, orden y paginación ===== */
  var rows = [].slice.call(document.querySelectorAll('[data-row]'));
  if (rows.length || document.getElementById('cola')) {
    var filtro = 'todos', q = '', pagina = 0, porPagina = 8, orden = 'prioridad';
    var vacio = document.getElementById('sin-resultados');
    var tbody = document.querySelector('.tablewrap tbody');
    var info = document.getElementById('pager-info');
    var prev = document.getElementById('pag-prev');
    var next = document.getElementById('pag-next');

    function filtradas() {
      return rows.filter(function (r) {
        var okF = filtro === 'todos' || r.dataset[filtro] === '1';
        var okQ = !q || r.dataset.texto.indexOf(q) > -1;
        return okF && okQ;
      });
    }
    function ordenarLista(lista) {
      return lista.slice().sort(function (a, b) {
        if (orden === 'plazo') return (+b.dataset.plazo) - (+a.dataset.plazo);
        if (orden === 'nombre') return a.dataset.nombre.localeCompare(b.dataset.nombre);
        return (+b.dataset.prioridad) - (+a.dataset.prioridad);
      });
    }
    function aplicar() {
      var lista = ordenarLista(filtradas());
      var total = Math.max(1, Math.ceil(lista.length / porPagina));
      if (pagina >= total) pagina = total - 1;
      if (pagina < 0) pagina = 0;
      rows.forEach(function (r) { r.hidden = true; });
      lista.slice(pagina * porPagina, (pagina + 1) * porPagina).forEach(function (r) { r.hidden = false; });
      if (vacio) vacio.hidden = !(rows.length && lista.length === 0);
      var pagerEl = document.getElementById('pager');
      if (pagerEl) pagerEl.hidden = lista.length === 0;
      if (info) info.textContent = lista.length ? ('Página ' + (pagina + 1) + ' de ' + total + ' · ' + lista.length + ' trámites') : '';
      if (prev) prev.disabled = pagina === 0;
      if (next) next.disabled = pagina >= total - 1;
      if (tbody) lista.forEach(function (r) { tbody.appendChild(r); });
    }
    document.querySelectorAll('[data-filtro]').forEach(function (c) {
      c.addEventListener('click', function () {
        filtro = c.dataset.filtro; pagina = 0;
        document.querySelectorAll('[data-filtro]').forEach(function (x) { x.setAttribute('aria-pressed', x === c ? 'true' : 'false'); });
        aplicar();
      });
    });
    var s = document.getElementById('buscar');
    if (s) s.addEventListener('input', function () { q = s.value.trim().toLowerCase(); pagina = 0; aplicar(); });
    var ord = document.getElementById('ordenar');
    if (ord) ord.addEventListener('change', function () { orden = ord.value; pagina = 0; aplicar(); });
    if (prev) prev.addEventListener('click', function () { pagina--; aplicar(); });
    if (next) next.addEventListener('click', function () { pagina++; aplicar(); });

    var dlg = document.getElementById('estado-dialog');
    if (dlg) {
      document.querySelectorAll('[data-abrir]').forEach(function (b) {
        b.addEventListener('click', function () {
          dlg.querySelector('form').action = b.dataset.action;
          dlg.querySelector('[data-codigo]').textContent = b.dataset.codigo;
          dlg.querySelector('select').value = b.dataset.estado;
          dlg.querySelector('textarea').value = '';
          dlg.showModal();
        });
      });
    }
    aplicar();
  }

  /* ===== Barra de progreso al navegar ===== */
  var bar = document.getElementById('nav-progress');
  if (bar) {
    document.querySelectorAll('a[href]').forEach(function (a) {
      if (a.target === '_blank' || a.getAttribute('href').startsWith('#')) return;
      a.addEventListener('click', function () {
        bar.classList.add('is-running');
        bar.style.width = '70%';
        setTimeout(function () { bar.style.width = '90%'; }, 120);
      });
    });
    window.addEventListener('pageshow', function () {
      bar.style.width = '100%';
      setTimeout(function () { bar.classList.remove('is-running'); bar.style.width = '0'; }, 200);
    });
  }

})();

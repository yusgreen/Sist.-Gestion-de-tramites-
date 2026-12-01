/* Borradores: conserva los textos y archivos elegidos aunque cambies de pagina.
   Los archivos se guardan en el navegador (IndexedDB) y se borran al enviar el
   formulario, al pedir "Empezar de nuevo" o despues de 24 horas. */
(function () {
  'use strict';
  var forms = [].slice.call(document.querySelectorAll('form[data-draft]'));
  if (!forms.length || !window.indexedDB || !window.DataTransfer) return;
  try { new DataTransfer(); } catch (e) { return; }

  var TIENDA = 'borradores', MAX_BYTES = 25 * 1024 * 1024, HORAS = 24;
  var conexion = null;

  function abrir() {
    if (conexion) return conexion;
    conexion = new Promise(function (ok, mal) {
      var r = indexedDB.open('yau-borradores', 1);
      r.onupgradeneeded = function () {
        if (!r.result.objectStoreNames.contains(TIENDA)) r.result.createObjectStore(TIENDA);
      };
      r.onsuccess = function () { ok(r.result); };
      r.onerror = function () { mal(r.error); };
    });
    return conexion;
  }

  function conTienda(modo, fn) {
    return abrir().then(function (db) {
      return new Promise(function (ok, mal) {
        var tx = db.transaction(TIENDA, modo);
        var peticion = fn(tx.objectStore(TIENDA));
        tx.oncomplete = function () { ok(peticion ? peticion.result : undefined); };
        tx.onerror = function () { mal(tx.error); };
        tx.onabort = function () { mal(tx.error); };
      });
    }).catch(function () { return null; });
  }

  function leer(clave) { return conTienda('readonly', function (s) { return s.get(clave); }); }
  function guardar(clave, valor) { return conTienda('readwrite', function (s) { return s.put(valor, clave); }); }
  function borrar(clave) { return conTienda('readwrite', function (s) { return s.delete(clave); }); }

  function camposTexto(form) {
    return [].slice.call(form.querySelectorAll('input[name], select[name], textarea[name]')).filter(function (el) {
      var t = (el.type || '').toLowerCase();
      return t !== 'file' && t !== 'password' && t !== 'hidden' &&
        t !== 'checkbox' && t !== 'radio' && t !== 'submit';
    });
  }

  function capturar(form) {
    var estado = { ts: Date.now(), texto: {}, archivos: {}, omitidos: 0, paso: -1 };
    camposTexto(form).forEach(function (el) {
      if (el.value !== '') estado.texto[el.name] = el.value;
    });
    var total = 0;
    [].slice.call(form.querySelectorAll('input[type=file][name]')).forEach(function (inp) {
      var lista = [].slice.call(inp.files || []), guardarLista = [];
      lista.forEach(function (f) {
        if (total + f.size > MAX_BYTES) { estado.omitidos++; return; }
        total += f.size;
        guardarLista.push(f);
      });
      if (guardarLista.length) estado.archivos[inp.name] = guardarLista;
    });
    [].slice.call(form.querySelectorAll('.step')).forEach(function (s, i) {
      if (!s.hidden) estado.paso = i;
    });
    return estado;
  }

  function restaurar(form, b) {
    var r = { textos: 0, archivos: 0, omitidos: b.omitidos || 0 };
    if (b.texto) {
      camposTexto(form).forEach(function (el) {
        var v = b.texto[el.name];
        if (typeof v === 'string' && v !== '' && el.value !== v) {
          el.value = v;
          el.dispatchEvent(new Event('input', { bubbles: true }));
          el.dispatchEvent(new Event('change', { bubbles: true }));
          r.textos++;
        }
      });
    }
    if (b.archivos) {
      [].slice.call(form.querySelectorAll('input[type=file][name]')).forEach(function (inp) {
        var lista = b.archivos[inp.name];
        if (!lista || !lista.length) return;
        try {
          var dt = new DataTransfer();
          lista.forEach(function (item) {
            var f = (item instanceof File) ? item
              : new File([item], (item && item.name) || 'archivo', { type: (item && item.type) || '' });
            dt.items.add(f);
          });
          inp.files = dt.files;
          inp.dispatchEvent(new Event('change', { bubbles: true }));
          r.archivos += lista.length;
        } catch (e) { }
      });
    }
    return r;
  }

  function nota(form, clave, r) {
    var caja = document.createElement('div');
    caja.className = 'draft-note';
    caja.setAttribute('role', 'status');
    var texto = document.createElement('span');
    var msg = 'Recuperamos tu borrador de la última visita';
    if (r.archivos) msg += r.archivos === 1 ? ' con 1 archivo adjunto' : ' con ' + r.archivos + ' archivos adjuntos';
    msg += '. Aún no se ha enviado nada.';
    if (r.omitidos) msg += ' Por tamaño, ' + r.omitidos + ' archivo(s) no se guardaron.';
    texto.textContent = msg;
    var boton = document.createElement('button');
    boton.type = 'button';
    boton.className = 'btn-link';
    boton.textContent = 'Empezar de nuevo';
    boton.addEventListener('click', function () {
      borrar(clave).then(function () { window.location.reload(); });
    });
    caja.appendChild(texto);
    caja.appendChild(boton);
    form.insertBefore(caja, form.firstChild);
  }

  forms.forEach(function (form) {
    var clave = location.pathname || '/';
    var temporizador = null;

    function guardarAhora() {
      clearTimeout(temporizador);
      guardar(clave, capturar(form));
    }
    function guardarPronto() {
      clearTimeout(temporizador);
      temporizador = setTimeout(guardarAhora, 400);
    }

    form.addEventListener('input', guardarPronto);
    form.addEventListener('change', guardarAhora);
    form.addEventListener('archivos-cambiados', guardarAhora);
    form.addEventListener('submit', guardarAhora);
    document.addEventListener('draft:guardar', guardarAhora);
    window.addEventListener('pagehide', guardarAhora);

    var enviado = form.hasAttribute('data-draft-enviado');
    try {
      var marca = 'borrador-enviado:' + clave;
      if (sessionStorage.getItem(marca) === '1') { enviado = true; sessionStorage.removeItem(marca); }
    } catch (e) { }

    if (enviado) { borrar(clave); return; }

    leer(clave).then(function (b) {
      if (!b) return;
      if (!b.ts || Date.now() - b.ts > HORAS * 3600 * 1000) { borrar(clave); return; }
      var r = restaurar(form, b);
      if (r.textos || r.archivos || r.omitidos) nota(form, clave, r);
      if (b.paso > 0) document.dispatchEvent(new CustomEvent('draft:paso', { detail: b.paso }));
    });
  });
})();

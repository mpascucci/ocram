// The password shell (ocram/export/protect.py): derives the key (PBKDF2-SHA256), decrypts the page (AES-256-GCM)
// and replaces itself with it. A wrong password fails the AES-GCM tag. No network, no storage.
(function () {
  var form = document.getElementById('omr-form');
  var input = document.getElementById('omr-password');
  var button = document.getElementById('omr-open');
  var message = document.getElementById('omr-message');
  var payload = JSON.parse(document.getElementById('omr-payload').textContent);
  var AAD = new TextEncoder().encode('omr-html-1');   // protect.AAD

  function bytes(b64) {
    var raw = atob(b64), out = new Uint8Array(raw.length);
    for (var i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i);
    return out;
  }

  // what is derived from what was typed: no spaces, upper case (protect.normalise_password)
  function normalise(typed) { return typed.replace(/\s+/g, '').toUpperCase(); }

  async function decrypt(typed) {
    var base = await crypto.subtle.importKey('raw', new TextEncoder().encode(normalise(typed)), 'PBKDF2', false, ['deriveKey']);
    var key = await crypto.subtle.deriveKey(
      { name: 'PBKDF2', salt: bytes(payload.salt), iterations: payload.iter, hash: 'SHA-256' },
      base, { name: 'AES-GCM', length: 256 }, false, ['decrypt']);
    return new Uint8Array(await crypto.subtle.decrypt(
      { name: 'AES-GCM', iv: bytes(payload.iv), additionalData: AAD }, key, bytes(payload.data)));
  }

  // the container: 4 bytes (big endian) header length, the header (JSON: html, images), the images
  function show(plain) {
    var size = new DataView(plain.buffer, plain.byteOffset, 4).getUint32(0);
    var header = JSON.parse(new TextDecoder().decode(plain.subarray(4, 4 + size)));
    var html = header.html, at = 4 + size;
    header.images.forEach(function (n, i) {
      var url = URL.createObjectURL(new Blob([plain.subarray(at, at + n)], { type: 'image/jpeg' }));
      html = html.split('data-src="@' + i + '"').join('data-src="' + url + '"');
      at += n;
    });
    document.open();
    document.write(html);
    document.close();
  }

  form.addEventListener('submit', async function (event) {
    event.preventDefault();
    message.textContent = '';
    if (!(window.crypto && crypto.subtle)) {
      message.textContent = 'This browser cannot open the page. Download the file and open it from your computer, or use an up-to-date browser.';
      return;
    }
    if (!normalise(input.value)) { input.focus(); return; }
    button.disabled = true;
    message.style.color = '#5f6c7b';
    message.textContent = 'Opening...';
    try {
      show(await decrypt(input.value));
    } catch (e) {
      message.style.color = '#b3261e';
      message.textContent = 'Wrong password. Check it and try again.';
      button.disabled = false;
      input.select();
    }
  });
})();

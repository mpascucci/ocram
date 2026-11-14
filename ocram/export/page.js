// The student's page (ocram/export/html.py): draws each question's image on its canvas when it scrolls into
// view. No network, no storage. The right-click menu is off on the page (it discourages, it doesn't prevent).
(function () {
  document.addEventListener('contextmenu', function (e) { e.preventDefault(); });
  var canvases = Array.prototype.slice.call(document.querySelectorAll('canvas[data-src]'));
  function draw(canvas) {
    var img = new Image();
    img.onload = function () {
      canvas.getContext('2d').drawImage(img, 0, 0, canvas.width, canvas.height);
      canvas.removeAttribute('data-src');
    };
    img.src = canvas.getAttribute('data-src');
  }
  if ('IntersectionObserver' in window) {
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (entry.isIntersecting) { observer.unobserve(entry.target); draw(entry.target); }
      });
    }, { root: document.querySelector('main'), rootMargin: '600px 0px' });
    canvases.forEach(function (c) { observer.observe(c); });
  } else {
    canvases.forEach(draw);
  }
})();

(function () {
  function onReady(callback) {
    if (document.readyState === 'loading') {
      document.addEventListener('DOMContentLoaded', callback);
    } else {
      callback();
    }
  }
  onReady(function () {
    var forms = document.getElementsByTagName('form');
    var i;
    for (i = 0; i < forms.length; i += 1) {
      if (forms[i].className.indexOf('confirm-form') !== -1) {
        forms[i].onsubmit = function () {
          return window.confirm(this.getAttribute('data-confirm') || '确定继续吗？');
        };
      }
      if (forms[i].getAttribute('data-disable-on-submit') === 'true') {
        forms[i].onsubmit = function () {
          var buttons = this.getElementsByTagName('button');
          var j;
          for (j = 0; j < buttons.length; j += 1) {
            buttons[j].disabled = true;
          }
          return true;
        };
      }
    }
  });
}());


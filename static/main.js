document.addEventListener('DOMContentLoaded', function () {

    // 1. Success messages close after 10 seconds.
    //    Errors and warnings stay until the user closes them.
    document.querySelectorAll('.alert-success').forEach(function (el) {
        setTimeout(function () {
            bootstrap.Alert.getOrCreateInstance(el).close();
        }, 10000);
    });

    // 2. Show / hide password button
    document.querySelectorAll('[data-toggle-password]').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var input = document.querySelector(btn.dataset.togglePassword);
            var show = input.type === 'password';
            input.type = show ? 'text' : 'password';
            btn.querySelector('i').className = show ? 'bi bi-eye-slash' : 'bi bi-eye';
        });
    });

    // 3. Stop double clicks: disable the submit button once a form is sent
    document.querySelectorAll('form[method="POST"]').forEach(function (form) {
        form.addEventListener('submit', function (e) {
            if (e.defaultPrevented) return;   // the user pressed Cancel on a confirm box
            var btn = form.querySelector('button:not([type]), button[type="submit"]');
            if (btn) btn.disabled = true;
        });
    });

    // 4. Sidebar on small screens: the menu button slides it in
    var sidebar = document.getElementById('sidebar');
    var backdrop = document.getElementById('sidebarBackdrop');
    var toggle = document.getElementById('sidebarToggle');
    if (sidebar && backdrop && toggle) {
        var setOpen = function (open) {
            sidebar.classList.toggle('open', open);
            backdrop.classList.toggle('show', open);
        };
        toggle.addEventListener('click', function () {
            setOpen(!sidebar.classList.contains('open'));
        });
        backdrop.addEventListener('click', function () { setOpen(false); });
        sidebar.querySelectorAll('a').forEach(function (a) {
            a.addEventListener('click', function () { setOpen(false); });
        });
    }

    // Re-enable buttons if the user comes back with the Back button
    window.addEventListener('pageshow', function () {
        document.querySelectorAll('button[disabled]').forEach(function (b) { b.disabled = false; });
    });
});
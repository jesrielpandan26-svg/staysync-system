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

    // 5. "Details" buttons in tables: show / hide the detail row under the record
    document.querySelectorAll('[data-details-toggle]').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var mainRow = btn.closest('tr');
            var detailRow = mainRow.nextElementSibling;
            var open = detailRow.hidden;          // hidden now, so we are opening it
            detailRow.hidden = !open;
            mainRow.classList.toggle('is-open', open);
            btn.setAttribute('aria-expanded', open);
            btn.querySelector('span').textContent = open ? 'Hide' : 'Details';
        });
    });

    // 6. Live search: hide table rows that don't match while the user types.
    //    Each main row has data-search="id name room contact"; its detail row hides with it.
    document.querySelectorAll('[data-live-search]').forEach(function (input) {
        var table = document.querySelector(input.dataset.liveSearch);
        var count = document.querySelector('[data-live-count]');
        var empty = table.querySelector('.live-empty');
        var filter = function () {
            var words = input.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
            var shown = 0, total = 0;
            table.querySelectorAll('tr[data-search]').forEach(function (row) {
                var match = words.every(function (w) { return row.dataset.search.indexOf(w) !== -1; });
                row.hidden = !match;
                var detail = row.nextElementSibling;
                if (detail && detail.classList.contains('detail-row') && !match && !detail.hidden) {
                    row.querySelector('[data-details-toggle]').click();   // close it properly
                }
                total++; if (match) shown++;
            });
            if (empty) empty.hidden = shown > 0 || total === 0;
            if (count) count.textContent = words.length ? 'Showing ' + shown + ' of ' + total + ' tenants' : '';
        };
        input.addEventListener('input', filter);
        filter();
    });

    // 7. Toast messages: show every toast that the page brought with it
    document.querySelectorAll('.app-toast').forEach(function (el) {
        bootstrap.Toast.getOrCreateInstance(el).show();
    });

    // 8. Dark mode switch in the sidebar (the choice is remembered in this browser)
    var themeBtn = document.querySelector('[data-theme-toggle]');
    var setThemeLabel = function () {
        if (!themeBtn) return;
        var dark = document.documentElement.getAttribute('data-bs-theme') === 'dark';
        themeBtn.querySelector('i').className = dark ? 'bi bi-sun' : 'bi bi-moon-stars';
        themeBtn.querySelector('span').textContent = dark ? 'Light mode' : 'Dark mode';
    };
    if (themeBtn) {
        setThemeLabel();
        themeBtn.addEventListener('click', function () {
            var dark = document.documentElement.getAttribute('data-bs-theme') !== 'dark';
            if (dark) document.documentElement.setAttribute('data-bs-theme', 'dark');
            else document.documentElement.removeAttribute('data-bs-theme');
            try { localStorage.setItem('staysync-theme', dark ? 'dark' : 'light'); } catch (e) {}
            setThemeLabel();
        });
    }

    // Re-enable buttons if the user comes back with the Back button
    window.addEventListener('pageshow', function () {
        document.querySelectorAll('button[disabled]').forEach(function (b) { b.disabled = false; });
    });
});
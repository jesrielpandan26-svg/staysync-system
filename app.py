"""StaySync web app (Flask): the routes/pages. Business rules live in core/managers.py."""
import os
from datetime import date
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.exceptions import RequestEntityTooLarge
from core.storage import JsonStorage
from core.managers import (
    AuthManager, RoomManager, TenantManager, RequestManager, AnnouncementManager,
    ProfileManager, PaymentManager, NotificationManager,
)
from core.models import MaintenanceRequest, Archivable, Tenant
from core.storage import StorageError
from core.exceptions import (
    BoardingHouseError, AuthenticationError, PermissionDeniedError,
    TenantNotFoundError,
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, 'data')   # always next to app.py, wherever you start it from

app = Flask(__name__)
# Use an environment variable in production; this default is for development only.
app.secret_key = os.environ.get("SECRET_KEY", "super_secret_dev_key")
# DEMO_MODE=1 (set on the hosted demo) shows the demo logins on the sign-in page
DEMO_MODE = os.environ.get("DEMO_MODE") == "1"

# ---- storage + managers (each manager gets the storage it needs)
user_storage = JsonStorage(os.path.join(DATA_DIR, 'users.json'))
room_storage = JsonStorage(os.path.join(DATA_DIR, 'rooms.json'))
tenant_storage = JsonStorage(os.path.join(DATA_DIR, 'tenants.json'))
request_storage = JsonStorage(os.path.join(DATA_DIR, 'requests.json'))
announcement_storage = JsonStorage(os.path.join(DATA_DIR, 'announcements.json'))
profile_storage = JsonStorage(os.path.join(DATA_DIR, 'profiles.json'))
payment_storage = JsonStorage(os.path.join(DATA_DIR, 'payments.json'))
notification_storage = JsonStorage(os.path.join(DATA_DIR, 'notifications.json'))
PHOTO_DIR = os.path.join(BASE_DIR, 'static', 'uploads', 'profiles')
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024   # reject any upload over 5 MB

auth_manager = AuthManager(user_storage)
room_manager = RoomManager(room_storage, tenant_storage)
tenant_manager = TenantManager(tenant_storage, room_manager)
request_manager = RequestManager(request_storage)
announcement_manager = AnnouncementManager(announcement_storage)
profile_manager = ProfileManager(profile_storage, PHOTO_DIR)
payment_manager = PaymentManager(payment_storage)
notification_manager = NotificationManager(notification_storage)


# ------------------------------------------------- automatic archive cleanup
@app.before_request
def purge_old_archive():
    """Before every page: delete archived items older than Archivable.ARCHIVE_DAYS,
    and set last month's 'Paid' tenants back to 'Unpaid' when a new month starts."""
    if request.endpoint == 'static':
        return
    for tenant_id in tenant_manager.purge_expired():
        auth_manager.remove_for_tenant(tenant_id)      # their login goes too
        profile_manager.delete_for_tenant(tenant_id)   # and their profile + photo
        payment_manager.delete_for_tenant(tenant_id)   # and their payment history
    request_manager.purge_expired()
    tenant_manager.reset_for_new_month(payment_manager)


@app.context_processor
def inject_sidebar():
    """Give every page the sidebar extras: the tenant's photo and the notification badges."""
    user = session.get('user')
    extras = {"my_photo": None, "badges": {}}
    if not user or request.endpoint == 'static':
        return extras
    if user.get('role') == 'admin':
        tenants = tenant_manager.list_tenants()
        extras["badges"] = {
            "admin_requests": sum(1 for r in request_manager.list_requests() if r.status == "Pending"),
            "admin_tenants": sum(1 for t in tenants if t.payment_status != "Paid"),
        }
    elif user.get('tenant_id'):
        extras["my_photo"] = photo_url(profile_manager.get_profile(user['tenant_id']))
        extras["badges"] = {
            "tenant_announcements": notification_manager.unread_announcements(
                user['user_id'], announcement_manager.list_all()),
            "tenant_requests": notification_manager.updated_requests(
                user['user_id'], request_manager.list_requests(user['tenant_id'])),
        }
    return extras


@app.template_filter('month_abbr')
def month_abbr(iso_date):
    """'2026-11-15' -> 'Nov' (used by the date chips on announcements)."""
    try:
        return date.fromisoformat(iso_date).strftime('%b')
    except (TypeError, ValueError):
        return ''


@app.template_filter('month_name')
def month_name(month):
    """'2026-12' -> 'December 2026' (used by the payment history)."""
    try:
        return date.fromisoformat(f"{month}-01").strftime('%B %Y')
    except (TypeError, ValueError):
        return month


# ---------------------------------------------------------- helpers
def home_for(role):
    """Return the dashboard page name for a role ('admin' or 'tenant')."""
    return 'admin_dashboard' if role == 'admin' else 'tenant_dashboard'


def tenant_is_archived(tenant_id):
    """True if this tenant is in the archive (or no longer exists), so they cannot log in."""
    try:
        return tenant_manager.get_tenant(tenant_id).is_archived
    except TenantNotFoundError:
        return True


def role_required(role):
    """Decorator: only lets a logged-in user with this role open the page."""
    def decorator(view):
        """Wrap a view function with the role check."""
        @wraps(view)
        def wrapper(*args, **kwargs):
            """Run the view only if the logged-in user has the required role."""
            user = session.get('user')
            try:
                auth_manager.require_role(user, role)
            except PermissionDeniedError as e:
                flash(str(e), 'danger')
                if user:  # logged in, but the wrong role
                    return redirect(url_for(home_for(user['role'])))
                return redirect(url_for('login'))
            if role == 'tenant' and tenant_is_archived(user['tenant_id']):
                session.pop('user', None)   # archived while still logged in
                flash("Your account is no longer active.", 'danger')
                return redirect(url_for('login'))
            if (role == 'tenant' and request.endpoint != 'tenant_profile'
                    and not profile_manager.has_profile(user['tenant_id'])):
                flash("Welcome! Please set up your profile first.", 'info')
                return redirect(url_for('tenant_profile'))
            return view(*args, **kwargs)
        return wrapper
    return decorator


def form_to_data(form):
    """Turn form fields into the dict TenantManager expects."""
    data = form.to_dict()
    percent = data.pop('discount_percent', None)
    if percent is not None:               # field was on the form
        if percent.strip() == '':
            data['discount_rate'] = ''    # blank = no discount
        else:
            try:
                data['discount_rate'] = float(percent) / 100
            except ValueError:
                data['discount_rate'] = 'invalid'  # manager reports the error
    return data


def tenant_row(tenant):
    """A tenant as a dict for templates, plus their computed bill."""
    row = tenant.to_dict()
    row['bill'] = tenant_manager.monthly_bill(tenant)
    profile = profile_manager.get_profile(tenant.tenant_id)
    row['has_profile'] = profile is not None
    row['photo_url'] = photo_url(profile)
    return row


def photo_url(profile):
    """URL of a profile photo, or None if there is no photo."""
    if profile and profile.photo:
        return url_for('static', filename='uploads/profiles/' + profile.photo)
    return None


# ------------------------------------------------------------ login
@app.route('/', methods=['GET', 'POST'])
def login():
    """Show the login form (GET) or check the username and password (POST)."""
    if 'user' in session:
        return redirect(url_for(home_for(session['user']['role'])))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        try:
            user = auth_manager.login(username, password)
        except AuthenticationError as e:
            flash(str(e), 'danger')
            return redirect(url_for('login'))
        else:
            # else: runs only when login() did NOT raise, i.e. the password was right.
            if user.role == 'tenant' and tenant_is_archived(user.tenant_id):
                flash("This account is no longer active.", 'danger')
                return redirect(url_for('login'))
            # Store only what we need. NEVER store the password hash.
            session['user'] = {
                "user_id": user.user_id,
                "username": user.username,
                "role": user.role,
                "tenant_id": user.tenant_id,
            }
            return redirect(url_for(home_for(user.role)))

    return render_template('login.html', demo_mode=DEMO_MODE)


@app.route('/logout')
def logout():
    """Clear the session and go back to the login page."""
    session.pop('user', None)
    flash("You have been logged out.", "success")
    return redirect(url_for('login'))


# ------------------------------------------------------------ admin
@app.route('/admin')
@role_required('admin')
def admin_dashboard():
    """Owner home page: counts, rent summary, occupancy, unpaid tenants and pending requests."""
    tenants = tenant_manager.list_tenants()
    rooms = room_manager.list_rooms()
    pending = [r for r in request_manager.list_requests() if r.status == "Pending"]
    stats = {
        "tenants": len(tenants),
        "rooms": len(rooms),
        "unpaid": sum(1 for t in tenants if t.payment_status != "Paid"),
        "capacity": sum(r.capacity for r in rooms),
        "pending": len(pending),
        "archived": len(tenant_manager.list_archived()) + len(request_manager.list_archived()),
        "no_profile": sum(1 for t in tenants if not profile_manager.has_profile(t.tenant_id)),
    }

    # ---- rent summary (polymorphism: each tenant type computes its own bill)
    expected = collected = 0.0
    unpaid_rows = []
    for t in tenants:
        try:
            bill = tenant_manager.monthly_bill(t)
        except BoardingHouseError:
            continue  # tenant points to a missing room; skip instead of crashing
        expected += bill
        if t.payment_status == "Paid":
            collected += bill
        else:
            unpaid_rows.append({"tenant_id": t.tenant_id, "name": t.name,
                                "room_number": t.room_number, "bill": bill,
                                "photo_url": photo_url(profile_manager.get_profile(t.tenant_id))})
    rent = {
        "expected": expected,
        "collected": collected,
        "outstanding": expected - collected,
        "percent": round(collected / expected * 100) if expected else 0,
    }

    # ---- occupancy
    counts = [room_manager.occupancy(r.room_number) for r in rooms]
    occupied = sum(counts)
    occupancy = {
        "occupied": occupied,
        "capacity": stats["capacity"],
        "percent": round(occupied / stats["capacity"] * 100) if stats["capacity"] else 0,
        "full": sum(1 for r, n in zip(rooms, counts) if n >= r.capacity),
        "with_space": sum(1 for r, n in zip(rooms, counts) if n < r.capacity),
        "empty": sum(1 for n in counts if n == 0),
    }

    # ---- latest pending requests (newest first, show 5)
    by_id = {t.tenant_id: t for t in tenant_manager.list_tenants(include_archived=True)}
    pending_rows = []
    for req in pending[:5]:
        row = req.to_dict()
        tenant = by_id.get(req.tenant_id)
        row["tenant_name"] = tenant.name if tenant else "(removed tenant)"
        row["room_number"] = tenant.room_number if tenant else "-"
        pending_rows.append(row)

    return render_template('admin_dashboard.html', user=session['user'], stats=stats,
                           rent=rent, occupancy=occupancy,
                           unpaid_rows=unpaid_rows[:5], unpaid_total=len(unpaid_rows),
                           pending_rows=pending_rows)

@app.route('/admin/rooms', methods=['GET', 'POST'])
@role_required('admin')
def admin_rooms():
    """List all rooms with occupancy (GET) or add a new room (POST)."""
    if request.method == 'POST':
        try:
            room = room_manager.add_room(request.form)
            flash(f"Room {room.room_number} added.", 'success')
        except BoardingHouseError as e:
            flash(str(e), 'danger')
        return redirect(url_for('admin_rooms'))

    tenants = tenant_manager.list_tenants()
    rows = []
    for room in room_manager.list_rooms():
        row = room.to_dict()
        row['occupancy'] = room_manager.occupancy(room.room_number)
        row['occupants'] = []
        for t in tenants:
            if t.room_number == room.room_number:
                info = t.to_dict()
                info['photo_url'] = photo_url(profile_manager.get_profile(t.tenant_id))
                info['bill'] = tenant_manager.monthly_bill(t)
                row['occupants'].append(info)
        rows.append(row)
    return render_template('admin_rooms.html', rooms=rows)


@app.route('/admin/rooms/<number>/delete', methods=['POST'])
@role_required('admin')
def delete_room(number):
    """Delete an empty room."""
    try:
        room_manager.delete_room(number)
        flash(f"Room {number} deleted.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_rooms'))


@app.route('/admin/tenants')
@role_required('admin')
def admin_tenants():
    """List all tenants, or only those matching the search box."""
    q = request.args.get('q', '').strip()
    found = tenant_manager.search_tenants(q) if q else tenant_manager.list_tenants()
    return render_template('admin_tenants.html',
                           tenants=[tenant_row(t) for t in found], q=q)


@app.route('/admin/tenants/add', methods=['GET', 'POST'])
@role_required('admin')
def add_tenant():
    """Show the Add Tenant form (GET) or create the tenant and their login (POST)."""
    rooms = [r.to_dict() for r in room_manager.list_rooms()]
    if request.method == 'POST':
        try:
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '')
            if auth_manager.username_taken(username):
                raise BoardingHouseError(f"Username '{username}' is already taken.")

            tenant = tenant_manager.add_tenant(form_to_data(request.form))
            try:
                auth_manager.register({
                    "username": username, "password": password,
                    "role": "tenant", "tenant_id": tenant.tenant_id,
                })
            except BoardingHouseError:
                tenant_manager.delete_tenant(tenant.tenant_id)  # roll back
                raise
            flash(f"{tenant.name} added. Login: {username}", 'success')
            return redirect(url_for('admin_tenants'))
        except BoardingHouseError as e:
            flash(str(e), 'danger')
            return render_template('tenant_form.html', mode='add',
                                   form=request.form, rooms=rooms)
    # 'Add tenant here' on the room map pre-selects that room
    return render_template('tenant_form.html', mode='add', rooms=rooms,
                           form={'room_number': request.args.get('room', '')})


@app.route('/admin/tenants/<tenant_id>/edit', methods=['GET', 'POST'])
@role_required('admin')
def edit_tenant(tenant_id):
    """Show the Edit Tenant form (GET) or save the changes (POST)."""
    rooms = [r.to_dict() for r in room_manager.list_rooms()]
    try:
        tenant = tenant_manager.get_tenant(tenant_id)
    except TenantNotFoundError as e:
        flash(str(e), 'danger')
        return redirect(url_for('admin_tenants'))

    if request.method == 'POST':
        try:
            tenant_manager.update_tenant(tenant_id, form_to_data(request.form))
            flash("Tenant updated.", 'success')
            return redirect(url_for('admin_tenants'))
        except BoardingHouseError as e:
            flash(str(e), 'danger')
            form = tenant.to_dict()
            form.update(request.form.to_dict())
            return render_template('tenant_form.html', mode='edit', form=form,
                                   rooms=rooms, tenant_id=tenant_id)

    form = tenant.to_dict()
    if 'discount_rate' in form:
        form['discount_percent'] = round(form['discount_rate'] * 100, 2)
    return render_template('tenant_form.html', mode='edit', form=form,
                           rooms=rooms, tenant_id=tenant_id)


@app.route('/admin/tenants/<tenant_id>/archive', methods=['POST'])
@role_required('admin')
def archive_tenant(tenant_id):
    """Move a tenant to the archive (their login stops working)."""
    try:
        tenant = tenant_manager.archive_tenant(tenant_id)
        flash(f"{tenant.name} moved to the archive. Deleted for good in "
              f"{tenant.ARCHIVE_DAYS} days unless restored.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_tenants'))


@app.route('/admin/tenants/<tenant_id>/paid', methods=['POST'])
@role_required('admin')
def mark_paid(tenant_id):
    """Mark this month's rent as paid and save it in the payment history."""
    try:
        tenant = tenant_manager.get_tenant(tenant_id)
        bill = tenant_manager.monthly_bill(tenant)      # polymorphism: each type's own bill
        payment_manager.record_payment(tenant_id, bill)
        tenant_manager.mark_paid(tenant_id)
        flash(f"{tenant.name}'s rent of ₱{bill:,.2f} for this month is marked as paid.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    if request.form.get('next') == 'dashboard':   # button was pressed on the dashboard
        return redirect(url_for('admin_dashboard'))
    return redirect(url_for('admin_tenants'))


@app.route('/admin/tenants/<tenant_id>/profile')
@role_required('admin')
def admin_tenant_profile(tenant_id):
    """Owner view of one tenant: their details, photo and emergency contact."""
    try:
        tenant = tenant_manager.get_tenant(tenant_id)
    except TenantNotFoundError as e:
        flash(str(e), 'danger')
        return redirect(url_for('admin_tenants'))
    row = tenant.to_dict()
    if not tenant.is_archived:
        row['bill'] = tenant_manager.monthly_bill(tenant)
    profile = profile_manager.get_profile(tenant_id)
    payments = [p.to_dict() for p in payment_manager.list_for_tenant(tenant_id)]
    return render_template('admin_tenant_profile.html', tenant=row,
                           profile=profile.to_dict() if profile else None,
                           photo=photo_url(profile), payments=payments)


@app.route('/admin/api/bill-preview')
@role_required('admin')
def bill_preview():
    """Live bill preview for the tenant form. Builds a temporary Tenant object of the
    chosen type and asks it for its bill: polymorphism decides the amount."""
    try:
        room = room_manager.get_room(request.args.get('room', ''))
        try:
            percent = float(request.args.get('discount') or 0)
        except ValueError:
            return {"ok": False, "message": "Discount must be a number."}
        if not 0 <= percent <= 100:
            return {"ok": False, "message": "Discount must be between 0 and 100%."}
        discount = percent / 100
        sample = Tenant.from_dict({
            "tenant_id": "preview", "name": "preview", "contact_number": "-",
            "room_number": room.room_number, "move_in_date": "2000-01-01",
            "tenant_type": request.args.get('type'), "discount_rate": discount,
            "bed_number": 1, "deposit": 0,
        })
    except BoardingHouseError as e:
        return {"ok": False, "message": str(e)}
    else:
        bill = sample.compute_monthly_bill(room.monthly_rate)
        return {"ok": True, "bill": bill, "rate": room.monthly_rate,
                "type": type(sample).__name__}


# ------------------------------------------------------------ archive
@app.route('/admin/archive')
@role_required('admin')
def admin_archive():
    """The archive (recycle bin): archived tenants and resolved requests."""
    names = {t.tenant_id: t.name for t in tenant_manager.list_tenants(include_archived=True)}
    tenants = []
    for t in tenant_manager.list_archived():
        row = t.to_dict()
        row['days_left'] = t.days_left()
        tenants.append(row)
    requests_ = []
    for r in request_manager.list_archived():
        row = r.to_dict()
        row['tenant_name'] = names.get(r.tenant_id, "(deleted tenant)")
        row['days_left'] = r.days_left()
        requests_.append(row)
    return render_template('admin_archive.html', tenants=tenants,
                           requests=requests_, days=Archivable.ARCHIVE_DAYS)


@app.route('/admin/archive/tenants/<tenant_id>/restore', methods=['POST'])
@role_required('admin')
def restore_tenant(tenant_id):
    """Bring a tenant back from the archive."""
    try:
        tenant = tenant_manager.restore_tenant(tenant_id)
        flash(f"{tenant.name} was restored.", 'success')
    except BoardingHouseError as e:
        flash(f"Cannot restore: {e}", 'danger')
    return redirect(url_for('admin_archive'))


@app.route('/admin/archive/tenants/<tenant_id>/delete', methods=['POST'])
@role_required('admin')
def delete_tenant_forever(tenant_id):
    """Delete an archived tenant and their login for good."""
    try:
        tenant_manager.delete_tenant(tenant_id)
        auth_manager.remove_for_tenant(tenant_id)
        profile_manager.delete_for_tenant(tenant_id)
        payment_manager.delete_for_tenant(tenant_id)
        flash("Tenant deleted for good.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_archive'))


@app.route('/admin/archive/requests/<request_id>/reopen', methods=['POST'])
@role_required('admin')
def reopen_request(request_id):
    """Move a request out of the archive and set it back to Pending."""
    try:
        request_manager.reopen(request_id)
        flash("Request reopened. It is back in Requests as Pending.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_archive'))


@app.route('/admin/archive/requests/<request_id>/delete', methods=['POST'])
@role_required('admin')
def delete_request_forever(request_id):
    """Delete an archived request for good."""
    try:
        request_manager.delete_request(request_id)
        flash("Request deleted for good.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_archive'))


# ----------------------------------------------------------- tenant
@app.route('/tenant')
@role_required('tenant')
def tenant_dashboard():
    """Tenant home page: room key tag, monthly bill, open requests and latest announcements."""
    user = session['user']
    try:
        tenant = tenant_row(tenant_manager.get_tenant(user['tenant_id']))
    except BoardingHouseError:
        tenant = None  # account exists but the tenant record is missing
    my_requests = request_manager.list_requests(user['tenant_id'])
    open_requests = [r.to_dict() for r in my_requests if r.status != "Resolved"]
    latest_news = [a.to_dict() for a in announcement_manager.list_all()[:2]]
    payments = [p.to_dict() for p in payment_manager.list_for_tenant(user['tenant_id'])[:6]]
    return render_template('tenant_dashboard.html', user=user, tenant=tenant,
                           open_requests=open_requests, latest_news=latest_news,
                           payments=payments)

    # ------------------------------------------- admin: maintenance requests
@app.route('/admin/requests')
@role_required('admin')
def admin_requests():
    """List every maintenance request with the tenant's name and room."""
    tenants = {t.tenant_id: t for t in tenant_manager.list_tenants(include_archived=True)}
    rows = []
    for req in request_manager.list_requests():
        row = req.to_dict()
        tenant = tenants.get(req.tenant_id)
        row['tenant_name'] = tenant.name if tenant else "(removed tenant)"
        row['room_number'] = tenant.room_number if tenant else "-"
        rows.append(row)
    return render_template('admin_requests.html', requests=rows,
                           statuses=MaintenanceRequest.STATUSES)


@app.route('/admin/requests/<request_id>/update', methods=['POST'])
@role_required('admin')
def update_request(request_id):
    """Change a request's status and save the owner's note."""
    try:
        request_manager.add_note(request_id, request.form.get('note'))
        request_manager.update_status(request_id, request.form.get('status'))
        if request.form.get('status') == "Resolved":
            flash("Request resolved and moved to the archive.", 'success')
        else:
            flash("Request updated.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_requests'))


# ---------------------------------------------- admin: announcements
@app.route('/admin/announcements', methods=['GET', 'POST'])
@role_required('admin')
def admin_announcements():
    """List announcements (GET) or post a new one (POST)."""
    if request.method == 'POST':
        try:
            announcement_manager.post(request.form)
            flash("Announcement posted.", 'success')
        except BoardingHouseError as e:
            flash(str(e), 'danger')
        return redirect(url_for('admin_announcements'))
    items = [a.to_dict() for a in announcement_manager.list_all()]
    return render_template('admin_announcements.html', announcements=items)


@app.route('/admin/announcements/<announcement_id>/delete', methods=['POST'])
@role_required('admin')
def delete_announcement(announcement_id):
    """Delete an announcement."""
    try:
        announcement_manager.delete(announcement_id)
        flash("Announcement deleted.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_announcements'))


# ----------------------------------------------------- tenant: profile
@app.route('/tenant/profile', methods=['GET', 'POST'])
@role_required('tenant')
def tenant_profile():
    """First-login profile setup, and later 'My Profile' editing."""
    tenant_id = session['user']['tenant_id']
    profile = profile_manager.get_profile(tenant_id)
    first_time = profile is None
    if request.method == 'POST':
        try:
            profile_manager.save_profile(tenant_id, request.form, request.files.get('photo'))
        except BoardingHouseError as e:
            flash(str(e), 'danger')
            form = request.form          # keep what they typed
        else:
            flash("Profile saved. Welcome to StaySync!" if first_time else "Profile updated.", 'success')
            return redirect(url_for('tenant_dashboard'))
    else:
        form = profile.to_dict() if profile else {}
    tenant = tenant_manager.get_tenant(tenant_id)
    return render_template('tenant_profile.html', form=form, first_time=first_time,
                           photo=photo_url(profile), tenant=tenant.to_dict())


@app.errorhandler(RequestEntityTooLarge)
def upload_too_large(error):
    """An upload was bigger than MAX_CONTENT_LENGTH: show a message instead of an error page."""
    flash("That file is too large (maximum 2 MB).", 'danger')
    return redirect(request.url)


# ------------------------------------------- tenant: requests + news
@app.route('/tenant/requests', methods=['GET', 'POST'])
@role_required('tenant')
def tenant_requests():
    """Tenant's own requests (GET) or submit a new request (POST)."""
    user = session['user']
    if request.method == 'POST':
        try:
            request_manager.submit({
                "tenant_id": user['tenant_id'],
                "category": request.form.get('category'),
                "description": request.form.get('description'),
            })
            flash("Request sent to the owner.", 'success')
        except BoardingHouseError as e:
            flash(str(e), 'danger')
        return redirect(url_for('tenant_requests'))
    my_requests = request_manager.list_requests(user['tenant_id'])
    updated = {r.request_id for r in my_requests
               if notification_manager.updated_requests(user['user_id'], [r])}
    notification_manager.mark_requests_seen(user['user_id'], my_requests)   # clears the badge
    mine = []
    for r in my_requests:
        row = r.to_dict()
        row['is_new'] = r.request_id in updated
        mine.append(row)
    return render_template('tenant_requests.html', requests=mine,
                           categories=RequestManager.CATEGORIES)


@app.route('/tenant/announcements')
@role_required('tenant')
def tenant_announcements():
    """Show all announcements to the tenant; new ones are marked and the badge clears."""
    user = session['user']
    announcements = announcement_manager.list_all()
    items = []
    for a in announcements:
        row = a.to_dict()
        row['is_new'] = notification_manager.unread_announcements(user['user_id'], [a]) > 0
        items.append(row)
    notification_manager.mark_announcements_seen(user['user_id'], announcements)
    return render_template('tenant_announcements.html', announcements=items)

@app.errorhandler(StorageError)
def storage_problem(error):
    """Show a clear error page when a data file is damaged."""
    return f"<h3>Data file problem</h3><p>{error}</p>", 500


if __name__ == '__main__':
    app.run(debug=True)
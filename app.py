import os
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, flash
from core.storage import JsonStorage
from core.managers import (
    AuthManager, RoomManager, TenantManager, RequestManager, AnnouncementManager,
)
from core.models import MaintenanceRequest
from core.exceptions import (
    BoardingHouseError, AuthenticationError, PermissionDeniedError,
    TenantNotFoundError,
)

app = Flask(__name__)
# Use an environment variable in production; this default is for development only.
app.secret_key = os.environ.get("SECRET_KEY", "super_secret_dev_key")

# ---- storage + managers (each manager gets the storage it needs)
user_storage = JsonStorage('data/users.json')
room_storage = JsonStorage('data/rooms.json')
tenant_storage = JsonStorage('data/tenants.json')
request_storage = JsonStorage('data/requests.json')
announcement_storage = JsonStorage('data/announcements.json')

auth_manager = AuthManager(user_storage)
room_manager = RoomManager(room_storage, tenant_storage)
tenant_manager = TenantManager(tenant_storage, room_manager)
request_manager = RequestManager(request_storage)
announcement_manager = AnnouncementManager(announcement_storage)


# ---------------------------------------------------------- helpers
def home_for(role):
    return 'admin_dashboard' if role == 'admin' else 'tenant_dashboard'


def role_required(role):
    """Decorator: only lets a logged-in user with this role open the page."""
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = session.get('user')
            try:
                auth_manager.require_role(user, role)
            except PermissionDeniedError as e:
                flash(str(e), 'danger')
                if user:  # logged in, but the wrong role
                    return redirect(url_for(home_for(user['role'])))
                return redirect(url_for('login'))
            return view(*args, **kwargs)
        return wrapper
    return decorator


def form_to_data(form):
    """Turn form fields into the dict TenantManager expects."""
    data = form.to_dict()
    percent = data.pop('discount_percent', '')
    if percent not in ('', None):
        try:
            data['discount_rate'] = float(percent) / 100
        except ValueError:
            data['discount_rate'] = 'invalid'  # manager reports the error
    return data


def tenant_row(tenant):
    """A tenant as a dict for templates, plus their computed bill."""
    row = tenant.to_dict()
    row['bill'] = tenant_manager.monthly_bill(tenant)
    return row


# ------------------------------------------------------------ login
@app.route('/', methods=['GET', 'POST'])
def login():
    if 'user' in session:
        return redirect(url_for(home_for(session['user']['role'])))

    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        try:
            user = auth_manager.login(username, password)
            # Store only what we need. NEVER store the password hash.
            session['user'] = {
                "user_id": user.user_id,
                "username": user.username,
                "role": user.role,
                "tenant_id": user.tenant_id,
            }
            return redirect(url_for(home_for(user.role)))
        except AuthenticationError as e:
            flash(str(e), 'danger')
            return redirect(url_for('login'))

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.pop('user', None)
    flash("You have been logged out.", "success")
    return redirect(url_for('login'))


# ------------------------------------------------------------ admin
@app.route('/admin')
@role_required('admin')
def admin_dashboard():
    tenants = tenant_manager.list_tenants()
    rooms = room_manager.list_rooms()
    stats = {
        "tenants": len(tenants),
        "rooms": len(rooms),
        "unpaid": sum(1 for t in tenants if t.payment_status != "Paid"),
        "capacity": sum(r.capacity for r in rooms),
        "pending": sum(1 for r in request_manager.list_requests()
                        if r.status == "Pending"),
    }
    return render_template('admin_dashboard.html', user=session['user'], stats=stats)


@app.route('/admin/rooms', methods=['GET', 'POST'])
@role_required('admin')
def admin_rooms():
    if request.method == 'POST':
        try:
            room = room_manager.add_room(request.form)
            flash(f"Room {room.room_number} added.", 'success')
        except BoardingHouseError as e:
            flash(str(e), 'danger')
        return redirect(url_for('admin_rooms'))

    rows = []
    for room in room_manager.list_rooms():
        row = room.to_dict()
        row['occupancy'] = room_manager.occupancy(room.room_number)
        rows.append(row)
    return render_template('admin_rooms.html', rooms=rows)


@app.route('/admin/rooms/<number>/delete', methods=['POST'])
@role_required('admin')
def delete_room(number):
    try:
        room_manager.delete_room(number)
        flash(f"Room {number} deleted.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_rooms'))


@app.route('/admin/tenants')
@role_required('admin')
def admin_tenants():
    q = request.args.get('q', '').strip()
    found = tenant_manager.search_tenants(q) if q else tenant_manager.list_tenants()
    return render_template('admin_tenants.html',
                           tenants=[tenant_row(t) for t in found], q=q)


@app.route('/admin/tenants/add', methods=['GET', 'POST'])
@role_required('admin')
def add_tenant():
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
    return render_template('tenant_form.html', mode='add', form={}, rooms=rooms)


@app.route('/admin/tenants/<tenant_id>/edit', methods=['GET', 'POST'])
@role_required('admin')
def edit_tenant(tenant_id):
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


@app.route('/admin/tenants/<tenant_id>/delete', methods=['POST'])
@role_required('admin')
def delete_tenant(tenant_id):
    try:
        tenant_manager.delete_tenant(tenant_id)
        auth_manager.remove_for_tenant(tenant_id)
        flash("Tenant and their login were removed.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_tenants'))


@app.route('/admin/tenants/<tenant_id>/paid', methods=['POST'])
@role_required('admin')
def mark_paid(tenant_id):
    try:
        tenant_manager.mark_paid(tenant_id)
        flash("Marked as paid.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_tenants'))


# ----------------------------------------------------------- tenant
@app.route('/tenant')
@role_required('tenant')
def tenant_dashboard():
    user = session['user']
    try:
        tenant = tenant_row(tenant_manager.get_tenant(user['tenant_id']))
    except BoardingHouseError:
        tenant = None  # account exists but the tenant record is missing
    return render_template('tenant_dashboard.html', user=user, tenant=tenant)

    # ------------------------------------------- admin: maintenance requests
@app.route('/admin/requests')
@role_required('admin')
def admin_requests():
    tenants = {t.tenant_id: t for t in tenant_manager.list_tenants()}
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
    try:
        request_manager.update_status(request_id, request.form.get('status'))
        request_manager.add_note(request_id, request.form.get('note'))
        flash("Request updated.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_requests'))


# ---------------------------------------------- admin: announcements
@app.route('/admin/announcements', methods=['GET', 'POST'])
@role_required('admin')
def admin_announcements():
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
    try:
        announcement_manager.delete(announcement_id)
        flash("Announcement deleted.", 'success')
    except BoardingHouseError as e:
        flash(str(e), 'danger')
    return redirect(url_for('admin_announcements'))


# ------------------------------------------- tenant: requests + news
@app.route('/tenant/requests', methods=['GET', 'POST'])
@role_required('tenant')
def tenant_requests():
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
    mine = [r.to_dict() for r in request_manager.list_requests(user['tenant_id'])]
    return render_template('tenant_requests.html', requests=mine,
                           categories=RequestManager.CATEGORIES)


@app.route('/tenant/announcements')
@role_required('tenant')
def tenant_announcements():
    items = [a.to_dict() for a in announcement_manager.list_all()]
    return render_template('tenant_announcements.html', announcements=items)

if __name__ == '__main__':
    app.run(debug=True)
from flask import Flask, render_template, request, redirect, url_for, flash, send_file, session
import mysql.connector
from datetime import datetime
import io
from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import letter
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps

app = Flask(__name__)
app.secret_key = "super_secret_key"

# Database Configuration (UPDATE THESE)
DB_CONFIG = {
    'host': 'localhost',
    'user': 'root',
    'password': '1234', # Your MySQL password
    'database': 'transport_db'
}

def get_db_connection():
    return mysql.connector.connect(**DB_CONFIG)

def init_db():
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Create Routes Table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS routes (
            route_id INT AUTO_INCREMENT PRIMARY KEY,
            source VARCHAR(100) NOT NULL,
            destination VARCHAR(100) NOT NULL,
            travel_date DATETIME NOT NULL,
            total_seats INT DEFAULT 40,
            available_seats INT DEFAULT 40,
            fare DECIMAL(10, 2) NOT NULL
        )
    ''')
    
    # Create Tickets Table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS tickets (
            ticket_id INT AUTO_INCREMENT PRIMARY KEY,
            passenger_name VARCHAR(100) NOT NULL,
            route_id INT,
            seats_booked INT,
            seat_numbers VARCHAR(255),
            status ENUM('BOOKED', 'CANCELLED') DEFAULT 'BOOKED',
            booked_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (route_id) REFERENCES routes(route_id)
        )
    ''')

    # Create Users Table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INT AUTO_INCREMENT PRIMARY KEY,
            username VARCHAR(50) UNIQUE NOT NULL,
            password VARCHAR(255) NOT NULL,
            role ENUM('user', 'admin') DEFAULT 'user'
        )
    ''')

    # Create a default admin account if it doesn't exist (Username: admin, Password: admin123)
    cursor.execute("SELECT * FROM users WHERE username = 'admin'")
    if not cursor.fetchone():
        hashed_pw = generate_password_hash('admin123')
        cursor.execute("INSERT INTO users (username, password, role) VALUES (%s, %s, 'admin')", ('admin', hashed_pw))
    
    # Insert sample route if empty
    cursor.execute("SELECT COUNT(*) FROM routes")
    if cursor.fetchone()[0] == 0:
        sample_routes = [
            ('New York', 'Boston', '2026-12-01 10:00:00', 40, 40, 50.00),
            ('Los Angeles', 'San Francisco', '2026-12-02 14:30:00', 40, 40, 45.00)
        ]
        cursor.executemany("INSERT INTO routes (source, destination, travel_date, total_seats, available_seats, fare) VALUES (%s, %s, %s, %s, %s, %s)", sample_routes)
    
    conn.commit()
    cursor.close()
    conn.close()

init_db()

# --- SECURITY DECORATORS ---
def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session or session.get('role') != 'user':
            flash("Please log in as a user to access this page.")
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session or session.get('role') != 'admin':
            flash("Admin access required.")
            return redirect(url_for('admin_login'))
        return f(*args, **kwargs)
    return decorated_function


# --- AUTHENTICATION ROUTES ---
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        hashed_pw = generate_password_hash(password)

        conn = get_db_connection()
        cursor = conn.cursor()
        try:
            cursor.execute("INSERT INTO users (username, password, role) VALUES (%s, %s, 'user')", (username, hashed_pw))
            conn.commit()
            flash("Registration successful! Please log in.")
            return redirect(url_for('login'))
        except mysql.connector.IntegrityError:
            flash("Username already exists. Choose another.")
        finally:
            cursor.close()
            conn.close()
            
    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM users WHERE username = %s AND role = 'user'", (username,))
        user = cursor.fetchone()
        cursor.close()
        conn.close()

        if user and check_password_hash(user['password'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']
            flash(f"Welcome back, {username}!")
            return redirect(url_for('index'))
        else:
            flash("Invalid username or password.")
            
    return render_template('login.html')

@app.route('/admin_login', methods=['GET', 'POST'])
def admin_login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM users WHERE username = %s AND role = 'admin'", (username,))
        admin = cursor.fetchone()
        cursor.close()
        conn.close()

        if admin and check_password_hash(admin['password'], password):
            session['user_id'] = admin['id']
            session['username'] = admin['username']
            session['role'] = admin['role']
            flash("Admin logged in successfully.")
            return redirect(url_for('admin'))
        else:
            flash("Invalid Admin credentials.")
            
    return render_template('admin_login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash("You have been logged out.")
    return redirect(url_for('index'))


# --- MAIN APPLICATION ROUTES ---
@app.route('/', methods=['GET', 'POST'])
def index():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    routes = []
    if request.method == 'POST':
        source = request.form['source']
        dest = request.form['destination']
        # Removed AND travel_date > NOW() for testing
        cursor.execute("SELECT * FROM routes WHERE source LIKE %s AND destination LIKE %s", (f"%{source}%", f"%{dest}%"))
        routes = cursor.fetchall()
    else:
        # Removed WHERE travel_date > NOW() for testing
        cursor.execute("SELECT * FROM routes")
        routes = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('index.html', routes=routes)

@app.route('/book/<int:route_id>', methods=['GET', 'POST'])
@login_required
def book(route_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    if request.method == 'POST':
        name = request.form['passenger_name']
        selected_seats = request.form.getlist('seats')
        
        if not selected_seats:
            flash('Please select at least one seat.')
            return redirect(url_for('book', route_id=route_id))
            
        seats_count = len(selected_seats)
        seat_csv = ",".join(selected_seats)
        
        # Concurrency/Double booking check
        cursor.execute("SELECT seat_numbers FROM tickets WHERE route_id = %s AND status = 'BOOKED'", (route_id,))
        booked_tickets = cursor.fetchall()
        all_booked = []
        for t in booked_tickets:
            all_booked.extend(t['seat_numbers'].split(','))
            
        conflict = any(seat in all_booked for seat in selected_seats)
        if conflict:
            flash('One or more selected seats were just booked. Try again.')
            return redirect(url_for('book', route_id=route_id))
            
        # Insert Ticket
        cursor.execute(
            "INSERT INTO tickets (passenger_name, route_id, seats_booked, seat_numbers) VALUES (%s, %s, %s, %s)",
            (name, route_id, seats_count, seat_csv)
        )
        ticket_id = cursor.lastrowid
        
        # Update Route Seats
        cursor.execute("UPDATE routes SET available_seats = available_seats - %s WHERE route_id = %s", (seats_count, route_id))
        conn.commit()
        cursor.close()
        conn.close()
        return redirect(url_for('confirm', ticket_id=ticket_id))

    # GET Request: Load layout
    cursor.execute("SELECT * FROM routes WHERE route_id = %s", (route_id,))
    route = cursor.fetchone()
    
    cursor.execute("SELECT seat_numbers FROM tickets WHERE route_id = %s AND status = 'BOOKED'", (route_id,))
    booked_tickets = cursor.fetchall()
    booked_seats = []
    for t in booked_tickets:
        booked_seats.extend([int(s) for s in t['seat_numbers'].split(',') if s])
        
    cursor.close()
    conn.close()
    return render_template('book.html', route=route, booked_seats=booked_seats)

@app.route('/confirm/<int:ticket_id>')
@login_required
def confirm(ticket_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute('''
        SELECT t.*, r.source, r.destination, r.travel_date, r.fare 
        FROM tickets t JOIN routes r ON t.route_id = r.route_id 
        WHERE t.ticket_id = %s
    ''', (ticket_id,))
    ticket = cursor.fetchone()
    cursor.close()
    conn.close()
    
    total_fare = ticket['seats_booked'] * ticket['fare']
    return render_template('confirm.html', ticket=ticket, total_fare=total_fare)

@app.route('/download/<int:ticket_id>')
@login_required
def download_ticket(ticket_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute('''
        SELECT t.*, r.source, r.destination, r.travel_date, r.fare 
        FROM tickets t JOIN routes r ON t.route_id = r.route_id 
        WHERE t.ticket_id = %s
    ''', (ticket_id,))
    ticket = cursor.fetchone()
    cursor.close()
    conn.close()

    buffer = io.BytesIO()
    p = canvas.Canvas(buffer, pagesize=letter)
    p.setFont("Helvetica-Bold", 20)
    p.drawString(200, 750, "Transport Ticket")
    
    p.setFont("Helvetica", 14)
    p.drawString(100, 700, f"Ticket ID: {ticket['ticket_id']}")
    p.drawString(100, 675, f"Passenger: {ticket['passenger_name']}")
    p.drawString(100, 650, f"Route: {ticket['source']} to {ticket['destination']}")
    p.drawString(100, 625, f"Date: {ticket['travel_date']}")
    p.drawString(100, 600, f"Seats: {ticket['seat_numbers']} ({ticket['seats_booked']} total)")
    p.drawString(100, 575, f"Total Fare: ₹ {ticket['seats_booked'] * ticket['fare']:.2f}")
    
    if ticket['status'] == 'CANCELLED':
        p.setFont("Helvetica-Bold", 70)
        p.setFillColorRGB(1, 0, 0) # Red
        p.saveState()
        p.translate(300, 400)
        p.rotate(45)
        p.drawCentredString(0, 0, "CANCELLED")
        p.restoreState()
    else:
        p.setFont("Helvetica-Bold", 70)
        p.setFillColorRGB(0, 0.5, 0) 
        p.saveState()
        p.translate(300, 400)
        p.rotate(45)
        p.drawCentredString(0, 0, "BOOKED")
        p.restoreState()

    p.showPage()
    p.save()
    buffer.seek(0)
    return send_file(buffer, as_attachment=True, download_name=f"Ticket_{ticket_id}.pdf", mimetype='application/pdf')

@app.route('/cancel', methods=['GET', 'POST'])
@login_required
def cancel():
    if request.method == 'POST':
        ticket_id = request.form['ticket_id']
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        
        cursor.execute("SELECT t.*, r.travel_date, r.fare FROM tickets t JOIN routes r ON t.route_id = r.route_id WHERE t.ticket_id = %s AND t.status = 'BOOKED'", (ticket_id,))
        ticket = cursor.fetchone()
        
        if not ticket:
            flash("Ticket not found or already cancelled.")
            return redirect(url_for('cancel'))
            
        time_diff = ticket['travel_date'] - datetime.now()
        hours = time_diff.total_seconds() / 3600
        total_paid = ticket['seats_booked'] * float(ticket['fare'])
        
        if hours >= 24: refund_pct = 0.90
        elif 6 <= hours < 24: refund_pct = 0.50
        else: refund_pct = 0.0
        
        refund_amount = total_paid * refund_pct
        
        # Soft Delete
        cursor.execute("UPDATE tickets SET status = 'CANCELLED' WHERE ticket_id = %s", (ticket_id,))
        # Restore Seats
        cursor.execute("UPDATE routes SET available_seats = available_seats + %s WHERE route_id = %s", (ticket['seats_booked'], ticket['route_id']))
        
        conn.commit()
        cursor.close()
        conn.close()
        
        return render_template('cancel.html', success=True, refund=refund_amount, pct=refund_pct*100)
        
    return render_template('cancel.html', success=False)


@app.route('/history', methods=['GET', 'POST'])
@login_required
def history():
    records = []
    if request.method == 'POST':
        name = request.form['passenger_name']
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute('''
            SELECT t.*, r.source, r.destination 
            FROM tickets t JOIN routes r ON t.route_id = r.route_id 
            WHERE t.passenger_name LIKE %s ORDER BY t.booked_at DESC
        ''', (f"%{name}%",))
        records = cursor.fetchall()
        cursor.close()
        conn.close()
    return render_template('history.html', records=records)

# --- ADMIN ROUTES ---

@app.route('/admin')
@admin_required
def admin():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT t.*, r.source, r.destination FROM tickets t JOIN routes r ON t.route_id = r.route_id ORDER BY t.booked_at DESC")
    tickets = cursor.fetchall()
    
    cursor.execute("SELECT * FROM routes")
    routes = cursor.fetchall()
    
    cursor.close()
    conn.close()
    return render_template('admin.html', tickets=tickets, routes=routes)

@app.route('/analytics')
@admin_required
def analytics():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    
    # Aggregation 1: Total bookings per route
    cursor.execute('''
        SELECT r.source, r.destination, COUNT(t.ticket_id) as total_bookings 
        FROM routes r LEFT JOIN tickets t ON r.route_id = t.route_id 
        GROUP BY r.route_id
    ''')
    route_bookings = cursor.fetchall()
    
    # Aggregation 2: Revenue Analytics (SUM) & constraints (status='BOOKED')
    cursor.execute('''
        SELECT SUM(t.seats_booked * r.fare) as total_revenue, MAX(r.fare) as max_fare, MIN(r.fare) as min_fare
        FROM tickets t JOIN routes r ON t.route_id = r.route_id 
        WHERE t.status = 'BOOKED'
    ''')
    revenue = cursor.fetchone()
    
    # Aggregation 3: Seats over time (Daily)
    cursor.execute('''
        SELECT DATE(t.booked_at) as book_date, SUM(t.seats_booked) as daily_seats 
        FROM tickets t 
        WHERE t.status = 'BOOKED'
        GROUP BY DATE(t.booked_at)
    ''')
    timeline = cursor.fetchall()
    
    cursor.close()
    conn.close()
    return render_template('analytics.html', route_bookings=route_bookings, revenue=revenue, timeline=timeline)

@app.route('/admin/add_route', methods=['POST'])
@admin_required
def add_route():
    source = request.form['source']
    destination = request.form['destination']
    total_seats = request.form['total_seats']
    fare = request.form['fare']
    
    # Safely format the HTML datetime to MySQL datetime
    raw_date = request.form['travel_date'].replace('T', ' ')
    if len(raw_date) == 16:  # If it looks like "YYYY-MM-DD HH:MM"
        raw_date += ':00'    # Add seconds

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute('''
            INSERT INTO routes (source, destination, travel_date, total_seats, available_seats, fare)
            VALUES (%s, %s, %s, %s, %s, %s)
        ''', (source, destination, raw_date, total_seats, total_seats, fare))
        conn.commit()
        flash("New route added successfully!")
    except Exception as e:
        flash(f"Error adding route: {str(e)}") # This will show you exactly what broke!
    finally:
        cursor.close()
        conn.close()
    
    return redirect(url_for('admin'))

@app.route('/admin/edit_route/<int:route_id>', methods=['GET', 'POST'])
@admin_required
def edit_route(route_id):
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        source = request.form['source']
        destination = request.form['destination']
        travel_date = request.form['travel_date'].replace('T', ' ')
        if len(travel_date) == 16: # Add seconds if missing
            travel_date += ':00'
        fare = request.form['fare']

        # We only update basic info to avoid messing up active seat math
        cursor.execute('''
            UPDATE routes SET source=%s, destination=%s, travel_date=%s, fare=%s WHERE route_id=%s
        ''', (source, destination, travel_date, fare, route_id))
        conn.commit()
        cursor.close()
        conn.close()
        flash("Route updated successfully!")
        return redirect(url_for('admin'))

    # GET request: Load the edit form
    cursor.execute("SELECT * FROM routes WHERE route_id = %s", (route_id,))
    route = cursor.fetchone()
    cursor.close()
    conn.close()
    return render_template('edit_route.html', route=route)

@app.route('/admin/delete_route/<int:route_id>')
@admin_required
def delete_route(route_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    
    # Safety Check: Are there tickets booked for this route?
    cursor.execute("SELECT COUNT(*) FROM tickets WHERE route_id = %s", (route_id,))
    ticket_count = cursor.fetchone()[0]
    
    if ticket_count > 0:
        flash("Cannot delete this route! There are existing tickets linked to it.")
    else:
        cursor.execute("DELETE FROM routes WHERE route_id = %s", (route_id,))
        conn.commit()
        flash("Route deleted successfully!")
        
    cursor.close()
    conn.close()
    return redirect(url_for('admin'))

if __name__ == '__main__':
    app.run(debug=True)
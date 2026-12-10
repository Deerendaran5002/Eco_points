import os
from functools import wraps
from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    jsonify,
)
import psycopg2
from psycopg2.extras import RealDictCursor

app = Flask(__name__)
app.secret_key = os.environ.get("SECRET_KEY", "eco-points-campus-secret-key")

# Update these values to match your PostgreSQL setup
DB_CONFIG = {
    "host": "localhost",
    "port": 5432,
    "dbname": "eco_points",
    "user": "postgres",           # or your PostgreSQL username
    "password": "ackerman",  # <-- replace with your Postgres password
}

# Point rates per kg by waste category
WASTE_RATES = {
    "plastic": 15,
    "paper": 10,
    "ewaste": 30,
    "organic": 5,
}


def get_db_connection():
    """Creates a new connection to PostgreSQL."""
    return psycopg2.connect(**DB_CONFIG, cursor_factory=RealDictCursor)


def init_db():
    """Creates the students table with reg_no and seeds sample rows if empty."""
    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS students (
                        id SERIAL PRIMARY KEY,
                        reg_no VARCHAR(50) UNIQUE NOT NULL,
                        student_name VARCHAR(100) NOT NULL,
                        waste_kg NUMERIC(10, 2) NOT NULL DEFAULT 0.00,
                        points INTEGER NOT NULL DEFAULT 0
                    );
                    """
                )
                cur.execute("SELECT COUNT(*) AS cnt FROM students;")
                if cur.fetchone()["cnt"] == 0:
                    cur.executemany(
                        """
                        INSERT INTO students (reg_no, student_name, waste_kg, points)
                        VALUES (%s, %s, %s, %s);
                        """,
                        [
                            ("24ITR001", "Aarav", 5.0, 50),
                            ("24ITR002", "Priya", 12.5, 150),
                        ],
                    )
    finally:
        conn.close()


def login_required(view_func):
    """Ensures a student is logged in before viewing the campus dashboard."""
    @wraps(view_func)
    def wrapped_view(*args, **kwargs):
        if "reg_no" not in session:
            return redirect(url_for("login"))
        return view_func(*args, **kwargs)
    return wrapped_view


# --- FUNCTION 1: Arithmetic & Comparison Operations ---
def calculate_points(waste_type, weight_kg):
    """Calculates eco points using multiplication and a 5kg bonus threshold."""
    rate = WASTE_RATES.get(waste_type, 5)
    base_points = weight_kg * rate

    # 20% bonus when logging 5.0 kg or more in a single entry
    if weight_kg >= 5.0:
        bonus = base_points * 0.20
        total_points = int(base_points + bonus)
    else:
        total_points = int(base_points)

    return total_points


# --- FUNCTION 2: Loop & Aggregation ---
def get_campus_stats(records):
    """Loops through student rows to compute totals and top contributor."""
    total_waste = 0.0
    total_points = 0
    top_student = "None"
    highest_points = -1

    for row in records:
        waste = float(row["waste_kg"])
        pts = int(row["points"])

        total_waste += waste
        total_points += pts

        if pts > highest_points:
            highest_points = pts
            top_student = f"{row['student_name']} ({row['reg_no']})"

    return {
        "total_waste": round(total_waste, 2),
        "total_points": total_points,
        "top_student": top_student,
    }


# --- FUNCTION 3: Reward Tier Classification ---
def get_reward_tier(points):
    """Returns a reward tier badge based on total eco points."""
    if points >= 200:
        return "🌳 Campus Eco-Champion"
    elif points >= 100:
        return "🌿 Green Warrior"
    else:
        return "🌱 Eco Starter"


def get_student_by_reg_no(reg_no):
    """Fetches a single student record by roll/register number."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT reg_no, student_name, waste_kg, points
                FROM students
                WHERE UPPER(reg_no) = UPPER(%s);
                """,
                (reg_no,),
            )
            return cur.fetchone()
    finally:
        conn.close()


def login_or_register_student(reg_no, student_name):
    """Registers a new student or updates an existing student's name if provided."""
    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO students (reg_no, student_name, waste_kg, points)
                    VALUES (%s, %s, 0.00, 0)
                    ON CONFLICT (reg_no)
                    DO UPDATE SET
                        student_name = CASE
                            WHEN EXCLUDED.student_name <> '' THEN EXCLUDED.student_name
                            ELSE students.student_name
                        END
                    RETURNING reg_no, student_name, waste_kg, points;
                    """,
                    (reg_no, student_name),
                )
                return cur.fetchone()
    finally:
        conn.close()


def fetch_all_students():
    """Fetches all student records ordered by eco points descending."""
    conn = get_db_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT reg_no, student_name, waste_kg, points
                FROM students
                ORDER BY points DESC, student_name ASC;
                """
            )
            return cur.fetchall()
    finally:
        conn.close()


def add_waste_log(reg_no, student_name, waste_type, weight_kg):
    """Calculates points and adds waste & points to the student record."""
    earned_points = calculate_points(waste_type, weight_kg)
    conn = get_db_connection()
    try:
        with conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO students (reg_no, student_name, waste_kg, points)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (reg_no)
                    DO UPDATE SET
                        student_name = EXCLUDED.student_name,
                        waste_kg = students.waste_kg + EXCLUDED.waste_kg,
                        points = students.points + EXCLUDED.points;
                    """,
                    (reg_no, student_name, weight_kg, earned_points),
                )
    finally:
        conn.close()
    return earned_points


# --- ROUTES ---
@app.route("/api/student/<reg_no>")
def api_student_lookup(reg_no):
    """Returns matching student info when the user enters a Roll No."""
    clean_reg = reg_no.strip().upper()
    student = get_student_by_reg_no(clean_reg)
    if student:
        return jsonify({
            "found": True,
            "reg_no": student["reg_no"],
            "student_name": student["student_name"],
            "points": int(student["points"]),
        })
    return jsonify({"found": False, "reg_no": clean_reg, "student_name": ""})


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        reg_no = request.form.get("reg_no", "").strip().upper()
        student_name = request.form.get("student_name", "").strip().title()

        if reg_no:
            existing = get_student_by_reg_no(reg_no)
            final_name = student_name or (existing["student_name"] if existing else "")

            if final_name:
                student = login_or_register_student(reg_no, final_name)
                session["reg_no"] = student["reg_no"]
                session["student_name"] = student["student_name"]
                return redirect(url_for("index"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/", methods=["GET", "POST"])
@login_required
def index():
    if request.method == "POST":
        reg_no = request.form.get("reg_no", session.get("reg_no", "")).strip().upper()
        student_name = request.form.get("student_name", session.get("student_name", "")).strip().title()
        waste_type = request.form.get("waste_type", "plastic")
        weight_kg = float(request.form.get("weight_kg", 0) or 0)

        if reg_no and student_name and weight_kg > 0:
            add_waste_log(reg_no, student_name, waste_type, weight_kg)
            session["reg_no"] = reg_no
            session["student_name"] = student_name

        return redirect(url_for("index"))

    rows = fetch_all_students()
    leaderboard = []
    for row in rows:
        pts = int(row["points"])
        leaderboard.append(
            {
                "reg_no": row["reg_no"],
                "name": row["student_name"],
                "waste_kg": round(float(row["waste_kg"]), 2),
                "points": pts,
                "tier": get_reward_tier(pts),
            }
        )

    stats = get_campus_stats(rows)
    return render_template(
        "index.html",
        leaderboard=leaderboard,
        stats=stats,
        current_reg_no=session.get("reg_no", ""),
        current_student_name=session.get("student_name", ""),
    )


if __name__ == "__main__":
    init_db()
    app.run(debug=True, port=5001)
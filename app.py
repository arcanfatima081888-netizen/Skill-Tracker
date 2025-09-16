import sqlite3
from flask import Flask, render_template, request, flash, redirect, url_for, Response
from datetime import datetime, timedelta
import csv
from io import StringIO
import threading
import math

app = Flask(__name__)
app.secret_key = 'your_secret_key_here'

# Use thread-local storage for database connections
thread_local = threading.local()

def get_db_connection():
    """Get a database connection for the current thread"""
    if not hasattr(thread_local, 'db_connection'):
        thread_local.db_connection = sqlite3.connect('skills.db', check_same_thread=False)
        thread_local.db_connection.row_factory = sqlite3.Row
    return thread_local.db_connection

def close_db_connection(e=None):
    """Close the database connection at the end of the request"""
    if hasattr(thread_local, 'db_connection'):
        thread_local.db_connection.close()
        delattr(thread_local, 'db_connection')

# Register the close_db_connection function to be called when the app context tears down
app.teardown_appcontext(close_db_connection)

# Initialize database with new tables
def init_db():
    conn = sqlite3.connect('skills.db')
    c = conn.cursor()
    c.execute('''CREATE TABLE IF NOT EXISTS skills
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                 name TEXT NOT NULL,
                 category TEXT NOT NULL,
                 proficiency TEXT NOT NULL,
                 notes TEXT,
                 total_hours REAL DEFAULT 0,
                 last_practiced TIMESTAMP,
                 created_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP)''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS practice_sessions
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                 skill_id INTEGER NOT NULL,
                 date TIMESTAMP NOT NULL,
                 duration REAL NOT NULL,
                 notes TEXT,
                 FOREIGN KEY (skill_id) REFERENCES skills (id))''')
    
    # New tables for streaks and badges
    c.execute('''CREATE TABLE IF NOT EXISTS streaks
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                 skill_id INTEGER,
                 current_streak INTEGER DEFAULT 0,
                 longest_streak INTEGER DEFAULT 0,
                 last_practice_date TIMESTAMP,
                 FOREIGN KEY (skill_id) REFERENCES skills (id))''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS badges
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                 name TEXT NOT NULL,
                 description TEXT NOT NULL,
                 criteria TEXT NOT NULL,
                 icon TEXT DEFAULT 'badge',
                 color TEXT DEFAULT '#4CAF50',
                 rarity TEXT DEFAULT 'common')''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS earned_badges
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                 badge_id INTEGER NOT NULL,
                 skill_id INTEGER,
                 earned_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                 FOREIGN KEY (badge_id) REFERENCES badges (id),
                 FOREIGN KEY (skill_id) REFERENCES skills (id))''')
    
    # Insert default badges if they don't exist
    default_badges = [
        ('First Steps', 'Logged your first practice session', 'first_practice', 'emoji_events', '#2196F3', 'common'),
        ('Consistent Learner', 'Practiced for 7 consecutive days', '7_day_streak', 'local_fire_department', '#FF9800', 'uncommon'),
        ('Dedicated', 'Practiced for 30 consecutive days', '30_day_streak', 'whatshot', '#F44336', 'rare'),
        ('Marathoner', 'Practiced for 100 consecutive days', '100_day_streak', 'directions_run', '#9C27B0', 'epic'),
        ('Hour Master', 'Logged 10 hours of practice', '10_hours', 'timer', '#4CAF50', 'common'),
        ('Veteran', 'Logged 100 hours of practice', '100_hours', 'military_tech', '#607D8B', 'rare'),
        ('Expert', 'Reached expert proficiency in a skill', 'expert_level', 'school', '#FFD700', 'epic'),
        ('Jack of All Trades', 'Learned 5 different skills', '5_skills', 'diversity_3', '#00BCD4', 'uncommon'),
        ('Master of Some', 'Learned 10 different skills', '10_skills', 'workspace_premium', '#E91E63', 'rare'),
        ('Skill Collector', 'Learned 25 different skills', '25_skills', 'collections', '#795548', 'epic'),
        ('Time Traveler', 'Logged practice sessions for 365 days', '365_days', 'history', '#3F51B5', 'legendary'),
        ('Master Craftsman', 'Logged 1000 hours across all skills', '1000_hours', 'construction', '#FF5722', 'legendary')
    ]
    
    c.execute("SELECT COUNT(*) FROM badges")
    if c.fetchone()[0] == 0:
        c.executemany("INSERT INTO badges (name, description, criteria, icon, color, rarity) VALUES (?, ?, ?, ?, ?, ?)", default_badges)
    
    conn.commit()
    conn.close()

# Database functions with proper connection handling
def get_all_skills():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM skills ORDER BY name")
    skills = c.fetchall()
    return skills

def get_skill(skill_id):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM skills WHERE id = ?", (skill_id,))
    skill = c.fetchone()
    return skill

def add_skill(name, category, proficiency, notes):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("INSERT INTO skills (name, category, proficiency, notes) VALUES (?, ?, ?, ?)",
              (name, category, proficiency, notes))
    skill_id = c.lastrowid
    
    # Initialize streak for new skill
    c.execute("INSERT INTO streaks (skill_id) VALUES (?)", (skill_id,))
    
    conn.commit()

def update_skill(skill_id, name, category, proficiency, notes):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("UPDATE skills SET name=?, category=?, proficiency=?, notes=? WHERE id=?",
              (name, category, proficiency, notes, skill_id))
    conn.commit()

def delete_skill(skill_id):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("DELETE FROM practice_sessions WHERE skill_id=?", (skill_id,))
    c.execute("DELETE FROM skills WHERE id=?", (skill_id,))
    c.execute("DELETE FROM streaks WHERE skill_id=?", (skill_id,))
    c.execute("DELETE FROM earned_badges WHERE skill_id=?", (skill_id,))
    conn.commit()

def add_practice_session(skill_id, date, duration, notes):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("INSERT INTO practice_sessions (skill_id, date, duration, notes) VALUES (?, ?, ?, ?)",
              (skill_id, date, duration, notes))
    
    c.execute("UPDATE skills SET total_hours = total_hours + ?, last_practiced = ? WHERE id = ?",
              (duration, date, skill_id))
    
    # Update streak information
    update_streak(skill_id, date, c)
    
    # Check for badge achievements
    check_badge_achievements(skill_id, c)
    
    conn.commit()

def get_practice_sessions(skill_id):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT * FROM practice_sessions WHERE skill_id = ? ORDER BY date DESC", (skill_id,))
    sessions = c.fetchall()
    return sessions

def get_recent_practice_sessions(limit=10):
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT ps.*, s.name as skill_name FROM practice_sessions ps " +
              "JOIN skills s ON ps.skill_id = s.id ORDER BY ps.date DESC LIMIT ?", (limit,))
    sessions = c.fetchall()
    return sessions

def get_skill_practice_summary(days=30):
    conn = get_db_connection()
    c = conn.cursor()
    cutoff_date = (datetime.now() - timedelta(days=days)).strftime('%Y-%m-%d %H:%M:%S')
    c.execute("SELECT s.id, s.name, s.category, SUM(ps.duration) as total_hours, " +
              "COUNT(ps.id) as session_count " +
              "FROM skills s LEFT JOIN practice_sessions ps ON s.id = ps.skill_id " +
              "AND ps.date >= ? " +
              "GROUP BY s.id ORDER by total_hours DESC", (cutoff_date,))
    summary = c.fetchall()
    return summary

def get_proficiency_counts():
    conn = get_db_connection()
    c = conn.cursor()
    c.execute("SELECT proficiency, COUNT(*) FROM skills GROUP BY proficiency")
    counts = dict(c.fetchall())
    
    all_levels = ['Beginner', 'Intermediate', 'Advanced', 'Expert']
    return {level: counts.get(level, 0) for level in all_levels}

def is_numeric_string(value):
    """Check if a string can be converted to a number (int or float)"""
    try:
        float(value)
        return True
    except ValueError:
        return False

# New functions for streaks and badges
def update_streak(skill_id, practice_date, cursor=None):
    if cursor is None:
        conn = get_db_connection()
        c = conn.cursor()
    else:
        c = cursor
    
    # Get current streak info
    c.execute("SELECT current_streak, longest_streak, last_practice_date FROM streaks WHERE skill_id = ?", (skill_id,))
    streak_info = c.fetchone()
    
    if not streak_info:
        # Initialize streak if it doesn't exist
        c.execute("INSERT INTO streaks (skill_id, current_streak, longest_streak, last_practice_date) VALUES (?, 1, 1, ?)",
                 (skill_id, practice_date))
        if cursor is None:
            conn.commit()
            conn.close()
        return
    
    current_streak, longest_streak, last_practice_date = streak_info
    
    if last_practice_date:
        last_date = datetime.strptime(last_practice_date, '%Y-%m-%d %H:%M:%S')
        practice_dt = datetime.strptime(practice_date, '%Y-%m-%d %H:%M:%S')
        
        # Check if practice was consecutive (within 36 hours of last practice)
        time_diff = practice_dt - last_date
        if time_diff <= timedelta(hours=36):
            # Continue streak
            new_streak = current_streak + 1
            new_longest = max(new_streak, longest_streak)
            c.execute("UPDATE streaks SET current_streak = ?, longest_streak = ?, last_practice_date = ? WHERE skill_id = ?",
                     (new_streak, new_longest, practice_date, skill_id))
        else:
            # Reset streak
            c.execute("UPDATE streaks SET current_streak = 1, last_practice_date = ? WHERE skill_id = ?",
                     (practice_date, skill_id))
    else:
        # First practice for this skill
        c.execute("UPDATE streaks SET current_streak = 1, longest_streak = 1, last_practice_date = ? WHERE skill_id = ?",
                 (practice_date, skill_id))
    
    if cursor is None:
        conn.commit()
        conn.close()

def check_badge_achievements(skill_id, cursor):
    # Get skill information
    cursor.execute("SELECT total_hours, proficiency FROM skills WHERE id = ?", (skill_id,))
    skill_info = cursor.fetchone()
    total_hours = skill_info[0] if skill_info and skill_info[0] else 0
    proficiency = skill_info[1] if skill_info else ''
    
    # Get streak information
    cursor.execute("SELECT current_streak FROM streaks WHERE skill_id = ?", (skill_id,))
    streak_info = cursor.fetchone()
    current_streak = streak_info[0] if streak_info else 0
    
    # Get count of all skills
    cursor.execute("SELECT COUNT(*) FROM skills")
    skills_count = cursor.fetchone()[0]
    
    # Get count of practice sessions
    cursor.execute("SELECT COUNT(*) FROM practice_sessions WHERE skill_id = ?", (skill_id,))
    sessions_count = cursor.fetchone()[0]
    
    # Get total practice days
    cursor.execute("SELECT COUNT(DISTINCT DATE(date)) FROM practice_sessions")
    practice_days = cursor.fetchone()[0] or 0
    
    # Get total hours across all skills
    cursor.execute("SELECT SUM(total_hours) FROM skills")
    total_all_hours = cursor.fetchone()[0] or 0
    
    # Check for various badge criteria
    badges_to_check = [
        ('first_practice', sessions_count >= 1),
        ('7_day_streak', current_streak >= 7),
        ('30_day_streak', current_streak >= 30),
        ('100_day_streak', current_streak >= 100),
        ('10_hours', total_hours >= 10),
        ('100_hours', total_hours >= 100),
        ('expert_level', proficiency == 'Expert'),
        ('5_skills', skills_count >= 5),
        ('10_skills', skills_count >= 10),
        ('25_skills', skills_count >= 25),
        ('365_days', practice_days >= 365),
        ('1000_hours', total_all_hours >= 1000)
    ]
    
    for criteria, condition in badges_to_check:
        if condition:
            # Check if badge already earned for this skill
            cursor.execute('''SELECT eb.id FROM earned_badges eb 
                           JOIN badges b ON eb.badge_id = b.id 
                           WHERE b.criteria = ? AND (eb.skill_id = ? OR eb.skill_id IS NULL)''', 
                           (criteria, skill_id))
            if not cursor.fetchone():
                # Award the badge
                cursor.execute("SELECT id FROM badges WHERE criteria = ?", (criteria,))
                badge_id_result = cursor.fetchone()
                if badge_id_result:
                    badge_id = badge_id_result[0]
                    cursor.execute("INSERT INTO earned_badges (badge_id, skill_id) VALUES (?, ?)",
                                 (badge_id, skill_id if criteria not in ['5_skills', '10_skills', '25_skills', '365_days', '1000_hours'] else None))

def get_earned_badges(skill_id=None):
    conn = get_db_connection()
    c = conn.cursor()
    
    if skill_id:
        c.execute('''SELECT b.id, b.name, b.description, b.icon, b.color, b.rarity, 
                     eb.earned_date, s.name as skill_name
                  FROM earned_badges eb
                  JOIN badges b ON eb.badge_id = b.id
                  LEFT JOIN skills s ON eb.skill_id = s.id
                  WHERE eb.skill_id = ? OR eb.skill_id IS NULL
                  ORDER BY eb.earned_date DESC''', (skill_id,))
    else:
        c.execute('''SELECT b.id, b.name, b.description, b.icon, b.color, b.rarity,
                     eb.earned_date, s.name as skill_name
                  FROM earned_badges eb
                  JOIN badges b ON eb.badge_id = b.id
                  LEFT JOIN skills s ON eb.skill_id = s.id
                  ORDER BY eb.earned_date DESC''')
    
    badges = c.fetchall()
    return badges

def get_all_badges():
    """Get all available badges, including unearned ones"""
    conn = get_db_connection()
    c = conn.cursor()
    
    c.execute('''SELECT b.*, 
                 CASE WHEN eb.id IS NOT NULL THEN 1 ELSE 0 END as earned,
                 eb.earned_date,
                 s.name as skill_name
                 FROM badges b
                 LEFT JOIN earned_badges eb ON b.id = eb.badge_id
                 LEFT JOIN skills s ON eb.skill_id = s.id
                 ORDER BY b.rarity DESC, b.name''')
    
    badges = c.fetchall()
    return badges

def get_streak_info(skill_id=None):
    conn = get_db_connection()
    c = conn.cursor()
    
    if skill_id:
        c.execute('''SELECT s.name, st.current_streak, st.longest_streak, st.last_practice_date
                  FROM streaks st
                  JOIN skills s ON st.skill_id = s.id
                  WHERE st.skill_id = ?''', (skill_id,))
    else:
        c.execute('''SELECT s.name, st.current_streak, st.longest_streak, st.last_practice_date
                  FROM streaks st
                  JOIN skills s ON st.skill_id = s.id
                  ORDER BY st.current_streak DESC''')
    
    streaks = c.fetchall()
    return streaks

def generate_progress_report():
    conn = get_db_connection()
    c = conn.cursor()
    
    # Get all skills with practice information
    c.execute('''SELECT s.name, s.category, s.proficiency, s.total_hours, 
                 COUNT(ps.id) as session_count, 
                 MAX(ps.date) as last_practiced,
                 st.current_streak, st.longest_streak
                 FROM skills s
                 LEFT JOIN practice_sessions ps ON s.id = ps.skill_id
                 LEFT JOIN streaks st ON s.id = st.skill_id
                 GROUP BY s.id
                 ORDER BY s.category, s.name''')
    
    skills = c.fetchall()
    
    # Get total statistics
    c.execute("SELECT COUNT(*), SUM(total_hours) FROM skills")
    total_result = c.fetchone()
    total_skills = total_result[0] if total_result else 0
    total_hours = total_result[1] if total_result and total_result[1] else 0
    
    c.execute("SELECT COUNT(*) FROM practice_sessions")
    total_sessions_result = c.fetchone()
    total_sessions = total_sessions_result[0] if total_sessions_result else 0
    
    # Get streak statistics
    c.execute("SELECT AVG(current_streak), MAX(current_streak), AVG(longest_streak), MAX(longest_streak) FROM streaks")
    streak_stats = c.fetchone()
    avg_streak = streak_stats[0] or 0
    max_streak = streak_stats[1] or 0
    avg_longest_streak = streak_stats[2] or 0
    max_longest_streak = streak_stats[3] or 0
    
    # Get badge statistics
    c.execute("SELECT COUNT(*) FROM earned_badges")
    total_badges = c.fetchone()[0] or 0
    
    c.execute("SELECT COUNT(DISTINCT badge_id) FROM earned_badges")
    unique_badges = c.fetchone()[0] or 0
    
    # Get practice frequency
    c.execute("SELECT COUNT(DISTINCT DATE(date)) FROM practice_sessions")
    practice_days = c.fetchone()[0] or 0
    
    # Get category distribution
    c.execute("SELECT category, COUNT(*) as count, SUM(total_hours) as hours FROM skills GROUP BY category ORDER BY hours DESC")
    categories = c.fetchall()
    
    # Get proficiency distribution
    c.execute("SELECT proficiency, COUNT(*) as count, SUM(total_hours) as hours FROM skills GROUP BY proficiency ORDER BY hours DESC")
    proficiencies = c.fetchall()
    
    # Get recent activity
    c.execute("SELECT DATE(date) as practice_date, SUM(duration) as total_hours, COUNT(*) as sessions FROM practice_sessions WHERE date >= date('now', '-30 days') GROUP BY DATE(date) ORDER BY practice_date DESC")
    recent_activity = c.fetchall()
    
    # Create CSV content
    output = StringIO()
    writer = csv.writer(output)
    
    # Write header
    writer.writerow(['SKILL TRACKER - COMPREHENSIVE PROGRESS REPORT'])
    writer.writerow(['Generated on', datetime.now().strftime('%Y-%m-%d %H:%M:%S')])
    writer.writerow(['Report Period', 'All Time'])
    writer.writerow([])
    
    # Overall Statistics
    writer.writerow(['OVERALL STATISTICS'])
    writer.writerow(['Total Skills', total_skills])
    writer.writerow(['Total Practice Hours', round(total_hours or 0, 2)])
    writer.writerow(['Total Practice Sessions', total_sessions])
    writer.writerow(['Total Practice Days', practice_days])
    writer.writerow(['Average Daily Practice (hours)', round(total_hours/max(practice_days, 1), 2) if practice_days > 0 else 0])
    writer.writerow(['Badges Earned', f"{total_badges} ({unique_badges} unique)"])
    writer.writerow(['Current Streak (avg/max)', f"{round(avg_streak, 1)} / {max_streak}"])
    writer.writerow(['Longest Streak (avg/max)', f"{round(avg_longest_streak, 1)} / {max_longest_streak}"])
    writer.writerow([])
    
    # Category Distribution
    writer.writerow(['CATEGORY DISTRIBUTION'])
    writer.writerow(['Category', 'Skills', 'Hours', 'Percentage'])
    for category in categories:
        category_name, skill_count, hours = category['category'], category['count'], category['hours'] or 0
        percentage = (hours / total_hours * 100) if total_hours > 0 else 0
        writer.writerow([category_name, skill_count, round(hours, 2), f"{round(percentage, 1)}%"])
    writer.writerow([])
    
    # Proficiency Distribution
    writer.writerow(['PROFICIENCY DISTRIBUTION'])
    writer.writerow(['Proficiency', 'Skills', 'Hours', 'Percentage'])
    for proficiency in proficiencies:
        prof_name, skill_count, hours = proficiency['proficiency'], proficiency['count'], proficiency['hours'] or 0
        percentage = (hours / total_hours * 100) if total_hours > 0 else 0
        writer.writerow([prof_name, skill_count, round(hours, 2), f"{round(percentage, 1)}%"])
    writer.writerow([])
    
    # Skills Summary
    writer.writerow(['SKILLS SUMMARY'])
    writer.writerow(['Name', 'Category', 'Proficiency', 'Total Hours', 'Sessions', 'Avg Session', 'Current Streak', 'Longest Streak', 'Last Practiced', 'Days Since Practice'])
    
    today = datetime.now().date()
    for skill in skills:
        name, category, proficiency, total_hours, session_count, last_practiced, current_streak, longest_streak = skill
        avg_session = round(total_hours / session_count, 2) if session_count > 0 else 0
        
        # Calculate days since last practice
        days_since = "N/A"
        if last_practiced:
            last_date = datetime.strptime(last_practiced, '%Y-%m-%d %H:%M:%S').date()
            days_since = (today - last_date).days
        
        writer.writerow([
            name, 
            category, 
            proficiency, 
            round(total_hours or 0, 2), 
            session_count or 0,
            avg_session,
            current_streak or 0,
            longest_streak or 0,
            last_practiced or 'Never',
            days_since
        ])
    
    # Recent Activity (last 30 days)
    writer.writerow([])
    writer.writerow(['RECENT ACTIVITY (LAST 30 DAYS)'])
    writer.writerow(['Date', 'Total Hours', 'Sessions'])
    for activity in recent_activity:
        writer.writerow([
            activity['practice_date'],
            round(activity['total_hours'] or 0, 2),
            activity['sessions'] or 0
        ])
    
    # Badges Summary
    writer.writerow([])
    writer.writerow(['BADGES EARNED'])
    badges = get_earned_badges()
    writer.writerow(['Badge Name', 'Description', 'Earned Date', 'Related Skill', 'Rarity'])
    for badge in badges:
        writer.writerow([
            badge['name'],
            badge['description'],
            badge['earned_date'],
            badge['skill_name'] or 'General',
            badge['rarity'].capitalize()
        ])
    
    output.seek(0)
    return output.getvalue()

# Routes for the new features
@app.route('/progress_report')
def progress_report():
    report = generate_progress_report()
    return Response(
        report,
        mimetype="text/csv",
        headers={"Content-disposition": "attachment; filename=skill_progress_report.csv"}
    )

@app.route('/achievements')
def achievements():
    badges = get_earned_badges()
    all_badges = get_all_badges()
    streaks = get_streak_info()
    
    # Calculate statistics for the dashboard
    total_badges = len(badges)
    unique_badges = len(set(badge['id'] for badge in badges))
    
    # Group badges by rarity
    rarity_counts = {}
    for badge in badges:
        rarity = badge['rarity']
        rarity_counts[rarity] = rarity_counts.get(rarity, 0) + 1
    
    # Get top streaks
    top_streaks = sorted([(s['name'], s['current_streak']) for s in streaks], key=lambda x: x[1], reverse=True)[:5]
    
    return render_template('achievements.html', 
                         badges=badges,
                         all_badges=all_badges,
                         streaks=streaks,
                         total_badges=total_badges,
                         unique_badges=unique_badges,
                         rarity_counts=rarity_counts,
                         top_streaks=top_streaks)

# Existing routes remain the same...
@app.route('/')
def index():
    skills = get_all_skills()
    recent_sessions = get_recent_practice_sessions(5)
    return render_template('index.html', skills=skills, recent_sessions=recent_sessions)

@app.route('/add_skill', methods=['GET', 'POST'])
def add_skill_page():
    if request.method == 'POST':
        name = request.form['name']
        category = request.form['category']
        proficiency = request.form['proficiency']
        notes = request.form.get('notes', '')
        
        # Validate that required fields are not empty
        if not name or not category or not proficiency:
            flash('Please fill in all required fields', 'error')
            return render_template('add_skill.html')
        
        # Validate that name, category, and proficiency are not numeric
        if is_numeric_string(name):
            flash('Skill name must be text, not a number', 'error')
            return render_template('add_skill.html')
            
        if is_numeric_string(category):
            flash('Category must be text, not a number', 'error')
            return render_template('add_skill.html')
            
        if is_numeric_string(proficiency):
            flash('Proficiency must be text, not a number', 'error')
            return render_template('add_skill.html')
        
        add_skill(name, category, proficiency, notes)
        flash('Skill added successfully!', 'success')
        return redirect(url_for('view_skills'))
    
    return render_template('add_skill.html')

@app.route('/skills')
def view_skills():
    skills = get_all_skills()
    return render_template('view_skills.html', skills=skills)

@app.route('/skill/<int:skill_id>')
def skill_detail(skill_id):
    skill = get_skill(skill_id)
    if not skill:
        flash('Skill not found', 'error')
        return redirect(url_for('view_skills'))
    
    sessions = get_practice_sessions(skill_id)
    badges = get_earned_badges(skill_id)
    streak_info = get_streak_info(skill_id)
    
    return render_template('skill_detail.html', skill=skill, sessions=sessions, badges=badges, streak_info=streak_info)

@app.route('/update_skill/<int:skill_id>', methods=['GET', 'POST'])
def update_skill_page(skill_id):
    skill = get_skill(skill_id)
    if not skill:
        flash('Skill not found', 'error')
        return redirect(url_for('view_skills'))
    
    if request.method == 'POST':
        name = request.form['name']
        category = request.form['category']
        proficiency = request.form['proficiency']
        notes = request.form.get('notes', '')
        
        # Validate that required fields are not empty
        if not name or not category or not proficiency:
            flash('Please fill in all required fields', 'error')
            return render_template('update_skill.html', skill=skill)
        
        # Validate that name, category, and proficiency are not numeric
        if is_numeric_string(name):
            flash('Skill name must be text, not a number', 'error')
            return render_template('update_skill.html', skill=skill)
            
        if is_numeric_string(category):
            flash('Category must be text, not a number', 'error')
            return render_template('update_skill.html', skill=skill)
            
        if is_numeric_string(proficiency):
            flash('Proficiency must be text, not a number', 'error')
            return render_template('update_skill.html', skill=skill)
        
        update_skill(skill_id, name, category, proficiency, notes)
        flash('Skill updated successfully!', 'success')
        return redirect(url_for('view_skills'))
    
    return render_template('update_skill.html', skill=skill)

@app.route('/delete_skill/<int:skill_id>')
def delete_skill_page(skill_id):
    skill = get_skill(skill_id)
    if not skill:
        flash('Skill not found', 'error')
    else:
        delete_skill(skill_id)
        flash('Skill deleted successfully!', 'success')
    return redirect(url_for('view_skills'))

@app.route('/add_practice/<int:skill_id>', methods=['GET', 'POST'])
def add_practice(skill_id):
    skill = get_skill(skill_id)
    if not skill:
        flash('Skill not found', 'error')
        return redirect(url_for('view_skills'))
    
    if request.method == 'POST':
        try:
            date_str = request.form['date']
            duration_str = request.form['duration']
            notes = request.form.get('notes', '')
            
            # Validate and convert duration
            try:
                duration = float(duration_str)
                if duration <= 0:
                    raise ValueError("Duration must be a positive number")
            except ValueError:
                flash('Duration must be a positive number', 'error')
                default_date = datetime.now().strftime('%Y-%m-%dT%H:%M')
                return render_template('add_practice.html', skill=skill, default_date=default_date)
            
            practice_date = datetime.strptime(date_str, '%Y-%m-%dT%H:%M')
            
            add_practice_session(skill_id, practice_date.strftime('%Y-%m-%d %H:%M:%S'), duration, notes)
            flash('Practice session logged successfully!', 'success')
            return redirect(url_for('skill_detail', skill_id=skill_id))
            
        except ValueError as e:
            if "time data" in str(e):
                flash('Invalid date format', 'error')
            else:
                flash(f'Error: {str(e)}', 'error')
        except Exception as e:
            flash(f'An unexpected error occurred: {str(e)}', 'error')
    
    default_date = datetime.now().strftime('%Y-%m-%dT%H:%M')
    return render_template('add_practice.html', skill=skill, default_date=default_date)

@app.route('/practice_history')
def practice_history():
    sessions = get_recent_practice_sessions(50)
    return render_template('practice_history.html', sessions=sessions)

@app.route('/dashboard')
def dashboard():
    skills = get_all_skills()
    proficiency_counts = get_proficiency_counts()
    monthly_summary = get_skill_practice_summary(30)
    
    total_hours = sum(skill['total_hours'] or 0 for skill in skills)
    total_skills = len(skills)
    
    proficiency_definitions = {
        'Beginner': 'Basic understanding, can perform tasks with guidance',
        'Intermediate': 'Good understanding, can perform tasks independently',
        'Advanced': 'Deep understanding, can solve complex problems',
        'Expert': 'Mastery, can teach others and develop new approaches'
    }
    
    return render_template('dashboard.html', 
                         proficiency_counts=proficiency_counts,
                         total_skills=total_skills,
                         total_hours=total_hours,
                         monthly_summary=monthly_summary,
                         proficiency_definitions=proficiency_definitions)

if __name__ == '__main__':
    init_db()
    app.run(debug=True, threaded=True)
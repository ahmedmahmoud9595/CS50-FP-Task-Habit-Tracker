# Task & Habit Tracker

### Video Demo: https://youtu.be/xEtf-k4cku8

## Description

A Responsive web application that helps users manage tasks and habits, track their completion status, and view upcoming, missed, or completed items with automatic local-time handling.

This project was built as a **CS50x Final Project**.

---

## Features

### Core Functionality

- Create, view, update, and delete tasks
- Create, view, and track habits
- Mark tasks and habits as completed
- Priority tagging for tasks and habits

### Tracking & Views

- View upcoming tasks and habits
- View completed tasks and habits
- View missed tasks and habits
- Track and delete retired habits

### Time Handling

- UTC-based time storage
- Automatic conversion to the user’s local timezone

---

## Tech Stack

- **Frontend:** HTML, CSS, JavaScript
- **Templating:** Jinja2
- **Backend:** Flask (Python)
- **Database:** SQLite (Flask-SQLAlchemy & SQLAlchemy)

---

## Authentication

User authentication is handled using **Flask sessions**.  
Each user can register, log in, and securely manage their own tasks and habits.

---

## Main Entities

- **Tasks:** One-time or scheduled items
- **Habits:** Repeating activities tracked over time
- **Recurrence:** Defines repetition rules for tasks and habits

---

## Deployment

The app can be run locally. Online deployment is planned for future updates.

---

## Running Locally

### Prerequisites

- Python 3

### Setup

1. Clone the repository
2. Install dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Run the Flask application:

   ```bash
   flask run
   ```

4. Open your browser and navigate to:

   http://127.0.0.1:5000

## Target Audience

- Students managing assignments and study habits
- Individuals looking for a simple personal productivity tool
- Users who want both task and habit tracking in one application

## Notes

This project focuses on simplicity, clarity, and core functionality, and represents my learning progress through the CS50x course.

---

## Challenges & Learnings

As this project was my first chance to dive into Database, I had hard time figuring out whether to use SQLAlchemy or Flask-SQLAlchemy. After reading a lot of documentations for both, I ended up using a mix of the two, Flask-SQLAlchemy as the ORM (db = SQLAlchemy() in models.py) and standard SQLAlchemy for queries (select, update, delete, etc.).

Therefore trying to show Database using flask-admin after sqlite cli was a bit confusing to set it up at first, But eventually I went with DB Browser for SQLite, which saved me a lot of time as all I wanted was to inspect the Database as I'm developing the app logic.

A hard lesson was that after I've done most the the project code, I had to change mostly all of its routes, models, helpers, etc to be UTC wise and to convert to local on display without errors, inaccurate due dates of task/habit creation or failures on habit-generation logic due to timezone inconsistency.

Beside some other difficulties with some aspects that were new to me, It was a fun and instructive journey for sure that not only taught me some new stuff but it definitely taught me how to handle new obstacles and to equip myself with required knowledge and tools to grow further.

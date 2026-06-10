from datetime import datetime, date, timedelta
# from dateutil.relativedelta import relativedelta    # pip install python-dateutil
# from flask import Flask, jsonify, redirect, render_template, request, session
# from flask_migrate import Migrate
# from flask_session import Session
from flask_sqlalchemy import SQLAlchemy
# import os
# from sqlalchemy import select, case, delete
# import uuid # for generating series_id strings
# from werkzeug.security import check_password_hash, generate_password_hash


db = SQLAlchemy()


# flask-sqlalchemy syntax
class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    username = db.Column(db.String(30), unique=True, nullable=False)
    hash = db.Column(db.String(128), nullable=False)
    # one-to-many relationship, user can have many tasks
    tasks = db.relationship("Task", backref="user", lazy=True)


class Task(db.Model):
    __tablename__ = 'tasks'
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    title = db.Column(db.String(80), nullable=False)
    is_completed = db.Column(db.Boolean, default=False, nullable=False)
    # db.CheckConstraint enforces valid values, block anything else
    priority = db.Column(db.String(10), db.CheckConstraint("priority IN ('low', 'medium', 'high')"), default="medium", nullable=False)
    # default due_date as DateTime >> default=datetime.utcnow
    due_date = db.Column(db.DateTime(timezone=True), default=datetime.utcnow, nullable=False)
    notes = db.Column(db.Text(2000), nullable=True) # db.Text or db.String(2000)
    repeat = db.Column(db.String(10), db.CheckConstraint("repeat IN ('none', 'daily', 'weekly', 'monthly')"), default="none", nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), server_default=db.func.now(), nullable=False)
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    # persistent series identifier for repeating series (nullable for one-off tasks)
    series_id = db.Column(db.String(36), nullable=True, index=True)
    is_series_retired = db.Column(db.Boolean, default=False, nullable=False)

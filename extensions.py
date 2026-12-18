"""Flask extensions shared by every layer (created once, bound to the app in app.py)."""

from flask_jwt_extended import JWTManager
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
jwt = JWTManager()

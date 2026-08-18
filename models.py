"""SQLAlchemy models. Device state and activity survive a restart."""

from datetime import datetime

from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import check_password_hash, generate_password_hash

db = SQLAlchemy()


class User(UserMixin, db.Model):
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    # werkzeug defaults to scrypt, which needs an OpenSSL build that provides
    # hashlib.scrypt - macOS system Python (LibreSSL) does not. pbkdf2 is
    # available on every supported platform, so pin it explicitly.
    PASSWORD_HASH_METHOD = 'pbkdf2:sha256:600000'

    def set_password(self, password):
        # The plaintext is never stored.
        self.password_hash = generate_password_hash(
            password, method=self.PASSWORD_HASH_METHOD)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def __repr__(self):
        return f'<User {self.username}>'


class Device(db.Model):
    __tablename__ = 'devices'
    __table_args__ = (db.UniqueConstraint('room', 'device_id', name='uq_room_device'),)

    id = db.Column(db.Integer, primary_key=True)
    room = db.Column(db.String(32), nullable=False, index=True)
    device_id = db.Column(db.String(32), nullable=False)
    device_type = db.Column(db.String(16), nullable=False)
    value = db.Column(db.Boolean, default=False, nullable=False)
    temperature = db.Column(db.Integer, nullable=True)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow,
                           onupdate=datetime.utcnow, nullable=False)

    def to_dict(self):
        state = {'value': self.value, 'type': self.device_type}
        if self.temperature is not None:
            state['temperature'] = self.temperature
        return state

    def __repr__(self):
        return f'<Device {self.room}/{self.device_id} value={self.value}>'


class Activity(db.Model):
    __tablename__ = 'activity'

    id = db.Column(db.Integer, primary_key=True)
    message = db.Column(db.String(255), nullable=False)
    source = db.Column(db.String(16), nullable=False, default='system')
    actor = db.Column(db.String(64), nullable=True)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow, nullable=False,
                          index=True)

    def to_dict(self):
        return {
            'message': self.message,
            'source': self.source,
            'actor': self.actor,
            'timestamp': self.timestamp.isoformat(),
        }

    def __repr__(self):
        return f'<Activity {self.message!r}>'

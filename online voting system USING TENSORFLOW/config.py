import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY") or "dev-change-this-in-production-secure-key"
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or f"sqlite:///{os.path.join(BASE_DIR, 'voting.db')}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "app", "static", "uploads")
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024
    FACE_MATCH_THRESHOLD = float(os.environ.get("FACE_MATCH_THRESHOLD") or 0.72)
    MAX_FACE_VERIFICATION_RETRIES = int(os.environ.get("MAX_FACE_VERIFICATION_RETRIES") or 5)
    MAX_FAILED_LOGINS = 5

from datetime import datetime, timedelta

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_user, logout_user

from app.extensions import db
from app.models import LoginHistory, User, VoterProfile, FaceImage
from app.utils import log_audit, notify_user

bp = Blueprint("auth", __name__)


def _record_login(user: User, success: bool, username_attempt: str = None):
    db.session.add(
        LoginHistory(
            user_id=user.id if user and success else None,
            username_attempt=username_attempt,
            success=success,
            ip_address=request.remote_addr,
            user_agent=(request.user_agent.string[:250] if request.user_agent else None),
        )
    )


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        if current_user.role == "admin":
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("voter.dashboard"))

    if request.method == "POST":
        identifier = (request.form.get("identifier") or "").strip()
        password = request.form.get("password") or ""
        user = User.query.filter(
            (User.username == identifier) | (User.email == identifier)
        ).first()

        if user and user.is_blocked:
            flash("Your account is blocked. Contact administrator.", "danger")
            _record_login(None, False, identifier)
            db.session.commit()
            return render_template("auth/login.html")

        if user and user.locked_until and user.locked_until > datetime.utcnow():
            flash("Account temporarily locked. Try again later.", "warning")
            return render_template("auth/login.html")

        if not user or not user.check_password(password):
            if user:
                user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
                from flask import current_app

                if user.failed_login_attempts >= current_app.config["MAX_FAILED_LOGINS"]:
                    user.locked_until = datetime.utcnow() + timedelta(minutes=30)
                    from app.models import FraudRecord

                    db.session.add(
                        FraudRecord(
                            record_type="multiple_failed_login",
                            user_id=user.id,
                            details="Account locked after failed attempts",
                        )
                    )
            _record_login(user if user else None, False, identifier)
            db.session.commit()
            flash("Invalid credentials.", "danger")
            return render_template("auth/login.html")

        if user.role == "voter" and not user.is_approved:
            flash("Your registration is pending admin approval.", "warning")
            _record_login(user, False, identifier)
            db.session.commit()
            return render_template("auth/login.html")

        if not user.is_active:
            flash("Account is inactive.", "danger")
            _record_login(user, False, identifier)
            db.session.commit()
            return render_template("auth/login.html")

        user.failed_login_attempts = 0
        user.locked_until = None
        login_user(user, remember=True)
        _record_login(user, True, identifier)
        log_audit("login", "User", user.id)
        db.session.commit()

        if user.role == "admin":
            return redirect(url_for("admin.dashboard"))
        return redirect(url_for("voter.dashboard"))

    return render_template("auth/login.html")


@bp.route("/signup", methods=["GET", "POST"])
def signup():
    if current_user.is_authenticated:
        return redirect(url_for("voter.dashboard"))

    if request.method == "POST":
        from werkzeug.utils import secure_filename
        import os
        from flask import current_app

        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        voter_id = (request.form.get("voter_id") or "").strip()
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        gender = (request.form.get("gender") or "").strip()
        address = (request.form.get("address") or "").strip()
        password = request.form.get("password") or ""
        password2 = request.form.get("password2") or ""
        dob_s = request.form.get("date_of_birth") or ""

        if User.query.filter_by(username=username).first():
            flash("Username already registered.", "danger")
            return render_template("auth/signup.html")
        if User.query.filter_by(email=email).first():
            flash("Email already registered.", "danger")
            return render_template("auth/signup.html")
        if VoterProfile.query.filter_by(voter_id=voter_id).first():
            flash("Voter ID already exists.", "danger")
            return render_template("auth/signup.html")
        if password != password2:
            flash("Passwords do not match.", "danger")
            return render_template("auth/signup.html")
        if len(password) < 6:
            flash("Password must be at least 6 characters.", "danger")
            return render_template("auth/signup.html")

        dob = None
        if dob_s:
            try:
                dob = datetime.strptime(dob_s, "%Y-%m-%d").date()
            except ValueError:
                pass

        user = User(
            username=username,
            email=email,
            role="voter",
            is_approved=False,
            is_active=True,
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()

        profile = VoterProfile(
            user_id=user.id,
            voter_id=voter_id,
            full_name=full_name,
            phone=phone,
            gender=gender,
            address=address,
            date_of_birth=dob,
            face_enrollment_status="pending",
        )
        db.session.add(profile)

        f = request.files.get("face_image")
        if f and f.filename:
            fn = secure_filename(f"{user.id}_{f.filename}")
            path = os.path.join(current_app.config["UPLOAD_FOLDER"], "faces", fn)
            f.save(path)
            rel = f"uploads/faces/{fn}"
            db.session.add(FaceImage(user_id=user.id, file_path=rel, is_clear=True))

        log_audit("voter_registration", "User", user.id, details=voter_id)
        notify_user(user.id, "Registration received", "Your account is pending admin approval.", "info")
        db.session.commit()
        flash("Registration successful. Wait for admin approval before login.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/signup.html")


@bp.route("/logout")
def logout():
    if current_user.is_authenticated:
        log_audit("logout", "User", current_user.id)
        db.session.commit()
        logout_user()
    flash("You have been logged out.", "info")
    return redirect(url_for("main.index"))


@bp.route("/change-password", methods=["GET", "POST"])
def change_password():
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        old = request.form.get("old_password") or ""
        new = request.form.get("new_password") or ""
        new2 = request.form.get("new_password2") or ""
        if not current_user.check_password(old):
            flash("Current password incorrect.", "danger")
        elif new != new2:
            flash("New passwords do not match.", "danger")
        elif len(new) < 6:
            flash("Password too short.", "danger")
        else:
            current_user.set_password(new)
            log_audit("password_change", "User", current_user.id)
            db.session.commit()
            flash("Password updated.", "success")
            if current_user.role == "admin":
                return redirect(url_for("admin.profile"))
            return redirect(url_for("voter.profile"))
    return render_template("auth/change_password.html")

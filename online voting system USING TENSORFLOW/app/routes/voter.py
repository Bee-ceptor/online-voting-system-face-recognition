import base64
import os
from datetime import datetime

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.face_service import verify_face_against_files
from app.models import (
    Candidate,
    Election,
    FaceImage,
    FaceVerificationLog,
    FraudRecord,
    InvalidVoteAttempt,
    Notification,
    User,
    Vote,
)
from app.utils import log_audit, notify_user

bp = Blueprint("voter", __name__)


@bp.before_request
def _voter_only():
    if not request.endpoint or not request.endpoint.startswith("voter."):
        return
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login"))
    if current_user.role != "voter":
        abort(403)
    if not current_user.is_approved:
        flash("Your account is pending approval.", "warning")
        return redirect(url_for("main.index"))
    if current_user.is_blocked:
        flash("Your account is blocked.", "danger")
        return redirect(url_for("auth.logout"))


@bp.route("/dashboard")
@login_required
def dashboard():
    prof = current_user.profile
    now = datetime.utcnow()
    elections = []
    for e in Election.query.filter(Election.is_closed == False, Election.is_active == True):
        if e.start_at <= now <= e.end_at and e.ballot_published:
            elections.append(e)
    upcoming = [e for e in Election.query.all() if e.start_at > now and not e.is_closed]
    completed = [e for e in Election.query.all() if e.end_at < now or e.is_closed]
    my_votes = {v.election_id for v in Vote.query.filter_by(voter_user_id=current_user.id)}
    notes = (
        Notification.query.filter_by(user_id=current_user.id)
        .order_by(Notification.created_at.desc())
        .limit(10)
        .all()
    )
    unread_notif_count = Notification.query.filter_by(
        user_id=current_user.id, is_read=False
    ).count()
    face_sample_count = FaceImage.query.filter_by(user_id=current_user.id).count()
    face_ready = prof.face_enrollment_status == "complete" and face_sample_count > 0
    return render_template(
        "voter/dashboard.html",
        prof=prof,
        elections=elections,
        upcoming=upcoming,
        completed=completed,
        my_votes=my_votes,
        now=now,
        notifications=notes,
        unread_notif_count=unread_notif_count,
        face_sample_count=face_sample_count,
        face_ready=face_ready,
    )


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    prof = current_user.profile
    if request.method == "POST":
        prof.phone = (request.form.get("phone") or "").strip()
        prof.address = (request.form.get("address") or "").strip()
        new_email = (request.form.get("email") or "").strip().lower()
        if new_email and new_email != current_user.email:
            if User.query.filter(User.email == new_email, User.id != current_user.id).first():
                flash("Email already in use.", "danger")
                return render_template("voter/profile.html", prof=prof)
            current_user.email = new_email
        log_audit("voter_profile_update", "User", current_user.id)
        db.session.commit()
        flash("Profile updated.", "success")
    return render_template("voter/profile.html", prof=prof)


@bp.route("/face", methods=["GET", "POST"])
@login_required
def face_enroll():
    prof = current_user.profile
    if request.method == "POST":
        from werkzeug.utils import secure_filename

        files = request.files.getlist("face_images")
        for f in files:
            if f and f.filename:
                fn = secure_filename(f"{current_user.id}_{f.filename}")
                path = os.path.join(current_app.config["UPLOAD_FOLDER"], "faces", fn)
                f.save(path)
                rel = f"uploads/faces/{fn}"
                db.session.add(FaceImage(user_id=current_user.id, file_path=rel, is_clear=True))
        if prof.face_enrollment_status == "needs_resubmit":
            prof.face_enrollment_status = "pending"
        prof.face_reupload_requested = False
        log_audit("face_upload", "User", current_user.id)
        db.session.commit()
        flash("Face images uploaded.", "success")
        return redirect(url_for("voter.face_enroll"))
    images = FaceImage.query.filter_by(user_id=current_user.id).all()
    return render_template("voter/face.html", prof=prof, images=images)


@bp.route("/elections")
@login_required
def elections():
    now = datetime.utcnow()
    active = []
    for e in Election.query.filter(Election.is_closed == False).order_by(Election.start_at):
        if e.start_at <= now <= e.end_at and e.is_active and e.ballot_published:
            active.append(e)
    all_e = Election.query.order_by(Election.start_at.desc()).all()
    my_votes = {v.election_id for v in Vote.query.filter_by(voter_user_id=current_user.id)}
    return render_template("voter/elections.html", active=active, all_elections=all_e, now=now, my_votes=my_votes)


@bp.route("/elections/<int:eid>")
@login_required
def election_detail(eid):
    e = Election.query.get_or_404(eid)
    cands = Candidate.query.filter_by(election_id=e.id).all()
    now = datetime.utcnow()
    voted = Vote.query.filter_by(voter_user_id=current_user.id, election_id=e.id).first()
    prof = current_user.profile
    face_ready = (
        prof
        and prof.face_enrollment_status == "complete"
        and FaceImage.query.filter_by(user_id=current_user.id).count() > 0
    )
    return render_template(
        "voter/election_detail.html",
        election=e,
        candidates=cands,
        now=now,
        voted=voted,
        face_ready=face_ready,
    )


@bp.route("/elections/<int:eid>/verify-face", methods=["POST"])
@login_required
def verify_face(eid):
    election = Election.query.get_or_404(eid)
    data = request.get_json(silent=True) or {}
    b64 = data.get("image") or ""
    if "," in b64:
        b64 = b64.split(",", 1)[1]
    try:
        raw = base64.b64decode(b64)
    except Exception:
        return jsonify({"ok": False, "message": "Invalid image data"}), 400

    if FraudRecord.query.filter_by(user_id=current_user.id, voting_restricted=True, resolved=False).count() > 0:
        return jsonify({"ok": False, "message": "Voting access restricted"}), 403

    files = [
        os.path.join(current_app.root_path, "static", fi.file_path)
        for fi in FaceImage.query.filter_by(user_id=current_user.id).all()
    ]
    threshold = current_app.config["FACE_MATCH_THRESHOLD"]
    ok, score = verify_face_against_files(raw, files, threshold)

    susp = score < threshold + 0.05 and not ok
    log = FaceVerificationLog(
        user_id=current_user.id,
        election_id=eid,
        success=ok,
        similarity_score=score,
        ip_address=request.remote_addr,
        user_agent=(request.user_agent.string[:250] if request.user_agent else None),
        suspicious=susp,
    )
    db.session.add(log)
    if not ok:
        db.session.add(
            FraudRecord(
                record_type="face_mismatch",
                user_id=current_user.id,
                election_id=eid,
                details=f"score={score:.4f}",
            )
        )
    log_audit("face_verify_attempt", "Election", eid, details=f"ok={ok} score={score:.4f}")
    db.session.commit()
    return jsonify({"ok": ok, "score": round(score, 4), "message": "Verified" if ok else "No match"})


@bp.route("/elections/<int:eid>/vote", methods=["GET", "POST"])
@login_required
def vote(eid):
    election = Election.query.get_or_404(eid)
    now = datetime.utcnow()
    prof = current_user.profile

    if prof.face_enrollment_status != "complete" or not FaceImage.query.filter_by(user_id=current_user.id).count():
        flash("Complete face enrollment before voting.", "warning")
        return redirect(url_for("voter.election_detail", eid=eid))

    if not (election.start_at <= now <= election.end_at and election.is_active and not election.is_closed):
        flash("Voting is not open for this election.", "danger")
        return redirect(url_for("voter.election_detail", eid=eid))

    if not election.ballot_published:
        flash("Ballot not yet published.", "warning")
        return redirect(url_for("voter.election_detail", eid=eid))

    if Vote.query.filter_by(voter_user_id=current_user.id, election_id=eid).first():
        flash("You have already voted.", "info")
        return redirect(url_for("voter.election_detail", eid=eid))

    cands = Candidate.query.filter_by(election_id=eid).all()
    if request.method == "POST":
        verified_flag = request.form.get("face_verified") == "1"
        score_s = request.form.get("verification_score") or "0"
        try:
            score = float(score_s)
        except ValueError:
            score = 0.0
        if not verified_flag or score < current_app.config["FACE_MATCH_THRESHOLD"]:
            db.session.add(
                InvalidVoteAttempt(
                    user_id=current_user.id,
                    election_id=eid,
                    reason="face_not_verified",
                )
            )
            db.session.commit()
            flash("Face verification required to submit vote.", "danger")
            return redirect(url_for("voter.vote", eid=eid))

        cid = int(request.form.get("candidate_id") or 0)
        cand = Candidate.query.filter_by(id=cid, election_id=eid).first()
        if not cand:
            flash("Invalid candidate.", "danger")
            return redirect(url_for("voter.vote", eid=eid))

        if Vote.query.filter_by(voter_user_id=current_user.id, election_id=eid).first():
            db.session.add(
                FraudRecord(
                    record_type="duplicate_vote_attempt",
                    user_id=current_user.id,
                    election_id=eid,
                )
            )
            db.session.commit()
            flash("Duplicate vote blocked.", "danger")
            return redirect(url_for("voter.election_detail", eid=eid))

        v = Vote(
            voter_user_id=current_user.id,
            election_id=eid,
            candidate_id=cand.id,
            face_verified=True,
            verification_score=score,
        )
        db.session.add(v)
        notify_user(
            current_user.id,
            "Vote recorded",
            f"Your vote for {election.title} was submitted successfully.",
            "success",
        )
        log_audit("vote_cast", "Election", eid, details=f"candidate={cand.id}")
        db.session.commit()
        flash("Your vote has been recorded.", "success")
        return redirect(url_for("voter.election_detail", eid=eid))

    return render_template(
        "voter/vote.html",
        election=election,
        candidates=cands,
        face_threshold=current_app.config["FACE_MATCH_THRESHOLD"],
    )


@bp.route("/results")
@login_required
def results_list():
    published = [
        e
        for e in Election.query.order_by(Election.end_at.desc()).all()
        if e.results_published and not e.results_hidden
    ]
    return render_template("voter/results_list.html", elections=published)


@bp.route("/results/<int:eid>")
@login_required
def results_detail(eid):
    e = Election.query.get_or_404(eid)
    if not e.results_published or e.results_hidden:
        flash("Results are not available.", "warning")
        return redirect(url_for("voter.results_list"))
    counts = (
        db.session.query(Candidate, db.func.count(Vote.id))
        .outerjoin(Vote, Vote.candidate_id == Candidate.id)
        .filter(Candidate.election_id == e.id)
        .group_by(Candidate.id)
        .all()
    )
    total = sum(c for _, c in counts) or 1
    winner = max(counts, key=lambda x: x[1]) if counts else None
    return render_template("voter/results_detail.html", election=e, counts=counts, total=total, winner=winner)


@bp.route("/notifications/read/<int:nid>", methods=["POST"])
@login_required
def notification_read(nid):
    n = Notification.query.filter_by(id=nid, user_id=current_user.id).first_or_404()
    n.is_read = True
    db.session.commit()
    return redirect(url_for("voter.dashboard"))

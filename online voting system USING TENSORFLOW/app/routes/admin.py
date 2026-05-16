import csv
import io
import os
from datetime import datetime

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import or_
from werkzeug.utils import secure_filename

from app.extensions import db
from app.models import (
    AuditLog,
    Candidate,
    Election,
    FaceImage,
    FaceVerificationLog,
    FraudRecord,
    InvalidVoteAttempt,
    LoginHistory,
    Notification,
    User,
    Vote,
    VoterProfile,
)
from app.utils import log_audit, notify_user

bp = Blueprint("admin", __name__)


@bp.before_request
def _before_admin():
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login"))
    if current_user.role != "admin":
        abort(403)


@bp.route("/dashboard")
@login_required
def dashboard():
    total_voters = User.query.filter_by(role="voter").count()
    total_elections = Election.query.count()
    total_votes = Vote.query.count()
    pending_faces = (
        db.session.query(User)
        .join(VoterProfile)
        .filter(
            VoterProfile.face_enrollment_status.in_(["pending", "needs_resubmit"]),
            User.is_approved == True,
        )
        .count()
    )
    now = datetime.utcnow()
    completed_elections = Election.query.filter(Election.end_at < now).count()
    pending_approvals = User.query.filter_by(role="voter", is_approved=False).count()
    recent_audit = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(8).all()
    return render_template(
        "admin/dashboard.html",
        total_voters=total_voters,
        total_elections=total_elections,
        total_votes=total_votes,
        pending_faces=pending_faces,
        completed_elections=completed_elections,
        pending_approvals=pending_approvals,
        recent_audit=recent_audit,
        now=now,
    )


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip()
        if email:
            current_user.email = email
        log_audit("admin_profile_update", "User", current_user.id)
        db.session.commit()
        flash("Profile updated.", "success")
    return render_template("admin/profile.html")


@bp.route("/voters")
@login_required
def voters():
    q = (request.args.get("q") or "").strip()
    query = User.query.filter_by(role="voter").join(VoterProfile)
    if q:
        like = f"%{q}%"
        query = query.filter(
            or_(
                VoterProfile.voter_id.ilike(like),
                VoterProfile.full_name.ilike(like),
                User.email.ilike(like),
                VoterProfile.phone.ilike(like),
            )
        )
    users = query.order_by(User.id.desc()).all()
    return render_template("admin/voters.html", users=users, q=q)


@bp.route("/voters/add", methods=["GET", "POST"])
@login_required
def voter_add():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        email = (request.form.get("email") or "").strip().lower()
        voter_id = (request.form.get("voter_id") or "").strip()
        full_name = (request.form.get("full_name") or "").strip()
        phone = (request.form.get("phone") or "").strip()
        password = request.form.get("password") or ""
        if User.query.filter_by(username=username).first() or User.query.filter_by(email=email).first():
            flash("Duplicate username or email.", "danger")
            return render_template("admin/voter_form.html", edit=None)
        if VoterProfile.query.filter_by(voter_id=voter_id).first():
            flash("Voter ID exists.", "danger")
            return render_template("admin/voter_form.html", edit=None)
        u = User(username=username, email=email, role="voter", is_approved=True, is_active=True)
        u.set_password(password or "changeme123")
        db.session.add(u)
        db.session.flush()
        gender = (request.form.get("gender") or "").strip()
        address = (request.form.get("address") or "").strip()
        dob_s = request.form.get("date_of_birth") or ""
        dob = None
        if dob_s:
            try:
                dob = datetime.strptime(dob_s, "%Y-%m-%d").date()
            except ValueError:
                pass
        db.session.add(
            VoterProfile(
                user_id=u.id,
                voter_id=voter_id,
                full_name=full_name,
                phone=phone,
                gender=gender or None,
                address=address or None,
                date_of_birth=dob,
                face_enrollment_status="pending",
            )
        )
        log_audit("admin_add_voter", "User", u.id)
        db.session.commit()
        flash("Voter added.", "success")
        return redirect(url_for("admin.voter_detail", uid=u.id))
    return render_template("admin/voter_form.html", edit=None)


@bp.route("/voters/<int:uid>")
@login_required
def voter_detail(uid):
    u = User.query.get_or_404(uid)
    if u.role != "voter":
        abort(404)
    prof = u.profile
    votes = Vote.query.filter_by(voter_user_id=u.id).order_by(Vote.cast_at.desc()).all()
    face_count = FaceImage.query.filter_by(user_id=u.id).count()
    return render_template(
        "admin/voter_detail.html",
        user=u,
        prof=prof,
        votes=votes,
        face_count=face_count,
    )


@bp.route("/voters/<int:uid>/edit", methods=["GET", "POST"])
@login_required
def voter_edit(uid):
    u = User.query.get_or_404(uid)
    if u.role != "voter":
        abort(404)
    prof = u.profile
    if request.method == "POST":
        new_vid = (request.form.get("voter_id") or "").strip()
        if new_vid != prof.voter_id:
            taken = VoterProfile.query.filter(
                VoterProfile.voter_id == new_vid,
                VoterProfile.user_id != u.id,
            ).first()
            if taken:
                flash("That voter ID is already assigned.", "danger")
                return render_template("admin/voter_form.html", edit=u)
            prof.voter_id = new_vid
        prof.full_name = (request.form.get("full_name") or "").strip()
        prof.phone = (request.form.get("phone") or "").strip()
        prof.address = (request.form.get("address") or "").strip()
        prof.gender = (request.form.get("gender") or "").strip() or None
        dob_s = request.form.get("date_of_birth") or ""
        if dob_s:
            try:
                prof.date_of_birth = datetime.strptime(dob_s, "%Y-%m-%d").date()
            except ValueError:
                pass
        else:
            prof.date_of_birth = None
        status = (request.form.get("face_enrollment_status") or "pending").strip()
        if status in ("pending", "complete", "needs_resubmit"):
            prof.face_enrollment_status = status
        u.email = (request.form.get("email") or "").strip().lower()
        u.is_active = request.form.get("is_active") == "on"
        u.is_approved = request.form.get("is_approved") == "on"
        log_audit("admin_edit_voter", "User", u.id)
        db.session.commit()
        flash("Voter updated.", "success")
        return redirect(url_for("admin.voter_detail", uid=u.id))
    return render_template("admin/voter_form.html", edit=u)


@bp.route("/voters/<int:uid>/delete", methods=["POST"])
@login_required
def voter_delete(uid):
    u = User.query.get_or_404(uid)
    if u.role != "admin":
        log_audit("admin_delete_voter", "User", uid)
        db.session.delete(u)
        db.session.commit()
        flash("Voter deleted.", "info")
    return redirect(url_for("admin.voters"))


@bp.route("/voters/<int:uid>/block", methods=["POST"])
@login_required
def voter_block(uid):
    u = User.query.get_or_404(uid)
    if u.role != "voter":
        abort(404)
    u.is_blocked = True
    u.is_active = False
    log_audit("admin_block_voter", "User", uid)
    db.session.commit()
    flash("Voter blocked.", "warning")
    return redirect(url_for("admin.voter_detail", uid=uid))


@bp.route("/voters/<int:uid>/unblock", methods=["POST"])
@login_required
def voter_unblock(uid):
    u = User.query.get_or_404(uid)
    if u.role != "voter":
        abort(404)
    u.is_blocked = False
    u.is_active = True
    u.failed_login_attempts = 0
    u.locked_until = None
    log_audit("admin_unblock_voter", "User", uid)
    db.session.commit()
    flash("Voter unblocked.", "success")
    return redirect(url_for("admin.voter_detail", uid=uid))


@bp.route("/voters/<int:uid>/reset-password", methods=["POST"])
@login_required
def voter_reset_password(uid):
    u = User.query.get_or_404(uid)
    new_pw = request.form.get("new_password") or "Reset@123"
    u.set_password(new_pw)
    notify_user(u.id, "Password reset", f"Your password was reset by admin. New temporary: {new_pw}", "warning")
    log_audit("admin_reset_password", "User", uid)
    db.session.commit()
    flash("Password reset and user notified.", "success")
    return redirect(url_for("admin.voter_detail", uid=uid))


@bp.route("/faces")
@login_required
def faces():
    users = (
        User.query.filter_by(role="voter")
        .join(VoterProfile)
        .order_by(User.id.desc())
        .all()
    )
    return render_template("admin/faces.html", users=users)


@bp.route("/faces/<int:user_id>")
@login_required
def face_detail(user_id):
    u = User.query.get_or_404(user_id)
    images = FaceImage.query.filter_by(user_id=u.id).all()
    return render_template("admin/face_detail.html", user=u, images=images)


@bp.route("/faces/<int:image_id>/delete", methods=["POST"])
@login_required
def face_delete(image_id):
    img = FaceImage.query.get_or_404(image_id)
    uid = img.user_id
    path = os.path.join(current_app.root_path, "static", img.file_path)
    if os.path.isfile(path):
        try:
            os.remove(path)
        except OSError:
            pass
    db.session.delete(img)
    log_audit("admin_delete_face_image", "FaceImage", image_id)
    db.session.commit()
    flash("Image removed.", "info")
    return redirect(url_for("admin.face_detail", user_id=uid))


@bp.route("/faces/<int:user_id>/rerequest", methods=["POST"])
@login_required
def face_rerequest(user_id):
    u = User.query.get_or_404(user_id)
    if u.profile:
        u.profile.face_reupload_requested = True
        u.profile.face_enrollment_status = "needs_resubmit"
    notify_user(u.id, "Face data required", "Please upload clear face images again.", "warning")
    log_audit("admin_rerequest_face", "User", user_id)
    db.session.commit()
    flash("Re-upload requested.", "success")
    return redirect(url_for("admin.face_detail", user_id=user_id))


@bp.route("/faces/<int:user_id>/complete", methods=["POST"])
@login_required
def face_complete(user_id):
    u = User.query.get_or_404(user_id)
    if u.profile:
        u.profile.face_enrollment_status = "complete"
        u.profile.face_reupload_requested = False
    for fi in FaceImage.query.filter_by(user_id=u.id):
        fi.enrollment_marked_by_admin = True
    log_audit("admin_face_enrollment_complete", "User", user_id)
    db.session.commit()
    flash("Face enrollment marked complete.", "success")
    return redirect(url_for("admin.face_detail", user_id=user_id))


@bp.route("/elections")
@login_required
def elections():
    all_e = Election.query.order_by(Election.start_at.desc()).all()
    now = datetime.utcnow()
    return render_template("admin/elections.html", elections=all_e, now=now)


@bp.route("/elections/<int:eid>")
@login_required
def election_detail(eid):
    e = Election.query.get_or_404(eid)
    now = datetime.utcnow()
    cand_count = Candidate.query.filter_by(election_id=e.id).count()
    vote_count = Vote.query.filter_by(election_id=e.id).count()
    counts = (
        db.session.query(Candidate, db.func.count(Vote.id))
        .outerjoin(Vote, Vote.candidate_id == Candidate.id)
        .filter(Candidate.election_id == e.id)
        .group_by(Candidate.id)
        .all()
    )
    total_v = sum(c for _, c in counts) or 0
    return render_template(
        "admin/election_detail.html",
        election=e,
        now=now,
        cand_count=cand_count,
        vote_count=vote_count,
        counts=counts,
        total_v=total_v,
    )


@bp.route("/elections/new", methods=["GET", "POST"])
@login_required
def election_new():
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        desc = (request.form.get("description") or "").strip()
        start_at = datetime.fromisoformat(request.form.get("start_at"))
        end_at = datetime.fromisoformat(request.form.get("end_at"))
        single = request.form.get("single_candidate_choice") == "on"
        e = Election(
            title=title,
            description=desc,
            start_at=start_at,
            end_at=end_at,
            single_candidate_choice=single,
        )
        db.session.add(e)
        log_audit("election_create", "Election", None)
        db.session.commit()
        flash("Election created.", "success")
        return redirect(url_for("admin.election_detail", eid=e.id))
    return render_template("admin/election_form.html", election=None)


@bp.route("/elections/<int:eid>/edit", methods=["GET", "POST"])
@login_required
def election_edit(eid):
    e = Election.query.get_or_404(eid)
    now = datetime.utcnow()
    if request.method == "POST":
        if e.start_at > now:
            e.title = (request.form.get("title") or "").strip()
            e.description = (request.form.get("description") or "").strip()
            e.start_at = datetime.fromisoformat(request.form.get("start_at"))
            e.end_at = datetime.fromisoformat(request.form.get("end_at"))
        e.single_candidate_choice = request.form.get("single_candidate_choice") == "on"
        e.is_active = request.form.get("is_active") == "on"
        log_audit("election_update", "Election", eid)
        db.session.commit()
        flash("Election updated.", "success")
        return redirect(url_for("admin.election_detail", eid=eid))
    return render_template("admin/election_form.html", election=e, now=now)


@bp.route("/elections/<int:eid>/close", methods=["POST"])
@login_required
def election_close(eid):
    e = Election.query.get_or_404(eid)
    e.is_closed = True
    e.is_active = False
    log_audit("election_close", "Election", eid)
    db.session.commit()
    flash("Election closed.", "info")
    return redirect(url_for("admin.election_detail", eid=eid))


@bp.route("/elections/<int:eid>/delete", methods=["POST"])
@login_required
def election_delete(eid):
    e = Election.query.get_or_404(eid)
    if e.votes.count() > 0:
        flash("Cannot delete election with votes.", "danger")
    else:
        db.session.delete(e)
        log_audit("election_delete", "Election", eid)
        db.session.commit()
        flash("Election deleted.", "info")
    return redirect(url_for("admin.elections"))


@bp.route("/elections/<int:eid>/ballot", methods=["GET", "POST"])
@login_required
def ballot_config(eid):
    e = Election.query.get_or_404(eid)
    if request.method == "POST":
        e.ballot_published = request.form.get("ballot_published") == "on"
        e.single_candidate_choice = request.form.get("single_candidate_choice") == "on"
        log_audit("ballot_config", "Election", eid)
        db.session.commit()
        flash("Ballot settings saved.", "success")
        return redirect(url_for("admin.election_detail", eid=eid))
    return render_template("admin/ballot.html", election=e)


@bp.route("/elections/<int:eid>/candidates")
@login_required
def candidates(eid):
    e = Election.query.get_or_404(eid)
    return render_template("admin/candidates.html", election=e)


@bp.route("/elections/<int:eid>/candidates/new", methods=["GET", "POST"])
@login_required
def candidate_new(eid):
    e = Election.query.get_or_404(eid)
    now = datetime.utcnow()
    if request.method == "POST":
        if e.start_at <= now and e.ballot_published:
            flash("Cannot add candidates after voting started.", "danger")
            return redirect(url_for("admin.election_detail", eid=eid))
        name = (request.form.get("name") or "").strip()
        symbol = (request.form.get("symbol") or "").strip()
        party = (request.form.get("party_or_department") or "").strip()
        c = Candidate(election_id=e.id, name=name, symbol=symbol, party_or_department=party)
        f = request.files.get("photo")
        if f and f.filename:
            fn = secure_filename(f"c{e.id}_{f.filename}")
            path = os.path.join(current_app.config["UPLOAD_FOLDER"], "candidates", fn)
            f.save(path)
            c.photo_path = f"uploads/candidates/{fn}"
        db.session.add(c)
        log_audit("candidate_add", "Candidate", None)
        db.session.commit()
        flash("Candidate added.", "success")
        return redirect(url_for("admin.election_detail", eid=eid))
    return render_template("admin/candidate_form.html", election=e, candidate=None)


@bp.route("/candidates/<int:cid>/edit", methods=["GET", "POST"])
@login_required
def candidate_edit(cid):
    c = Candidate.query.get_or_404(cid)
    e = c.election
    now = datetime.utcnow()
    if request.method == "POST":
        if e.start_at <= now and e.ballot_published and Vote.query.filter_by(election_id=e.id).count() > 0:
            flash("Cannot edit after votes exist.", "danger")
            return redirect(url_for("admin.election_detail", eid=e.id))
        c.name = (request.form.get("name") or "").strip()
        c.symbol = (request.form.get("symbol") or "").strip()
        c.party_or_department = (request.form.get("party_or_department") or "").strip()
        f = request.files.get("photo")
        if f and f.filename:
            fn = secure_filename(f"c{e.id}_{f.filename}")
            path = os.path.join(current_app.config["UPLOAD_FOLDER"], "candidates", fn)
            f.save(path)
            c.photo_path = f"uploads/candidates/{fn}"
        log_audit("candidate_edit", "Candidate", cid)
        db.session.commit()
        flash("Candidate updated.", "success")
        return redirect(url_for("admin.election_detail", eid=e.id))
    return render_template("admin/candidate_form.html", election=e, candidate=c)


@bp.route("/candidates/<int:cid>/delete", methods=["POST"])
@login_required
def candidate_delete(cid):
    c = Candidate.query.get_or_404(cid)
    eid = c.election_id
    if Vote.query.filter_by(candidate_id=c.id).count() > 0:
        flash("Cannot delete candidate with votes.", "danger")
    else:
        db.session.delete(c)
        log_audit("candidate_delete", "Candidate", cid)
        db.session.commit()
    return redirect(url_for("admin.election_detail", eid=eid))


@bp.route("/accounts")
@login_required
def accounts():
    pending = User.query.filter_by(role="voter", is_approved=False).all()
    blocked = User.query.filter_by(is_blocked=True).all()
    return render_template("admin/accounts.html", pending=pending, blocked=blocked)


@bp.route("/accounts/<int:uid>/approve", methods=["POST"])
@login_required
def account_approve(uid):
    u = User.query.get_or_404(uid)
    u.is_approved = True
    notify_user(uid, "Account approved", "You may now log in and complete face enrollment.", "success")
    log_audit("account_approve", "User", uid)
    db.session.commit()
    flash("Approved.", "success")
    return redirect(url_for("admin.accounts"))


@bp.route("/accounts/<int:uid>/block", methods=["POST"])
@login_required
def account_block(uid):
    u = User.query.get_or_404(uid)
    u.is_blocked = True
    u.is_active = False
    db.session.add(FraudRecord(record_type="admin_blocked", user_id=uid, details="Blocked by admin"))
    notify_user(uid, "Account blocked", "Your account has been blocked.", "danger")
    log_audit("account_block", "User", uid)
    db.session.commit()
    flash("User blocked.", "warning")
    return redirect(url_for("admin.accounts"))


@bp.route("/accounts/<int:uid>/unlock", methods=["POST"])
@login_required
def account_unlock(uid):
    u = User.query.get_or_404(uid)
    u.is_blocked = False
    u.is_active = True
    u.failed_login_attempts = 0
    u.locked_until = None
    log_audit("account_unlock", "User", uid)
    db.session.commit()
    flash("Account unlocked.", "success")
    return redirect(url_for("admin.accounts"))


@bp.route("/face-logs")
@login_required
def face_logs():
    logs = FaceVerificationLog.query.order_by(FaceVerificationLog.created_at.desc()).limit(200).all()
    return render_template("admin/face_logs.html", logs=logs)


@bp.route("/face-logs/<int:log_id>/review", methods=["POST"])
@login_required
def face_log_review(log_id):
    log = FaceVerificationLog.query.get_or_404(log_id)
    log.admin_reviewed = True
    log.suspicious = request.form.get("suspicious") == "on"
    db.session.commit()
    return redirect(url_for("admin.face_logs"))


@bp.route("/fraud")
@login_required
def fraud():
    rows = FraudRecord.query.order_by(FraudRecord.created_at.desc()).limit(200).all()
    return render_template("admin/fraud.html", rows=rows)


@bp.route("/fraud/<int:fid>/resolve", methods=["POST"])
@login_required
def fraud_resolve(fid):
    r = FraudRecord.query.get_or_404(fid)
    r.resolved = True
    r.flagged = request.form.get("flagged") == "on"
    r.voting_restricted = request.form.get("voting_restricted") == "on"
    db.session.commit()
    return redirect(url_for("admin.fraud"))


@bp.route("/fraud/<int:fid>/delete", methods=["POST"])
@login_required
def fraud_delete(fid):
    r = FraudRecord.query.get_or_404(fid)
    db.session.delete(r)
    log_audit("admin_delete_fraud_record", "FraudRecord", fid)
    db.session.commit()
    flash("Fraud record deleted.", "info")
    return redirect(url_for("admin.fraud"))


@bp.route("/invalid-votes")
@login_required
def invalid_votes():
    rows = InvalidVoteAttempt.query.order_by(InvalidVoteAttempt.created_at.desc()).limit(300).all()
    return render_template("admin/invalid_votes.html", rows=rows)


@bp.route("/votes")
@login_required
def votes_monitor():
    votes = Vote.query.order_by(Vote.cast_at.desc()).limit(300).all()
    return render_template("admin/votes.html", votes=votes)


@bp.route("/results/<int:eid>")
@login_required
def results(eid):
    e = Election.query.get_or_404(eid)
    counts = (
        db.session.query(Candidate, db.func.count(Vote.id))
        .outerjoin(Vote, Vote.candidate_id == Candidate.id)
        .filter(Candidate.election_id == e.id)
        .group_by(Candidate.id)
        .all()
    )
    total = sum(c for _, c in counts) or 1
    return render_template("admin/results.html", election=e, counts=counts, total=total)


@bp.route("/results/<int:eid>/publish", methods=["POST"])
@login_required
def results_publish(eid):
    e = Election.query.get_or_404(eid)
    e.results_published = request.form.get("results_published") == "on"
    e.results_hidden = request.form.get("results_hidden") == "on"
    db.session.commit()
    flash("Result visibility updated.", "success")
    return redirect(url_for("admin.election_detail", eid=eid))


@bp.route("/reports")
@login_required
def reports():
    return render_template("admin/reports.html")


@bp.route("/reports/participation.csv")
@login_required
def report_participation():
    rows = (
        db.session.query(VoterProfile.voter_id, VoterProfile.full_name, User.email, User.is_approved)
        .join(User, User.id == VoterProfile.user_id)
        .filter(User.role == "voter")
        .all()
    )
    si = io.StringIO()
    w = csv.writer(si)
    w.writerow(["voter_id", "full_name", "email", "approved"])
    for r in rows:
        w.writerow(r)
    return Response(
        si.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=participation.csv"},
    )


@bp.route("/reports/election-<int:eid>.csv")
@login_required
def report_election(eid):
    e = Election.query.get_or_404(eid)
    counts = (
        db.session.query(Candidate.name, db.func.count(Vote.id))
        .outerjoin(Vote, Vote.candidate_id == Candidate.id)
        .filter(Candidate.election_id == e.id)
        .group_by(Candidate.id)
        .all()
    )
    si = io.StringIO()
    w = csv.writer(si)
    w.writerow(["candidate", "votes"])
    for name, c in counts:
        w.writerow([name, c])
    return Response(
        si.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": f"attachment;filename=election_{eid}_results.csv"},
    )


@bp.route("/notifications", methods=["GET", "POST"])
@login_required
def notifications():
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()
        body = (request.form.get("body") or "").strip()
        scope = request.form.get("scope") or "all"
        if scope == "all":
            for u in User.query.filter_by(role="voter").all():
                notify_user(u.id, title, body, "info")
        else:
            uid = int(request.form.get("user_id") or 0)
            if uid:
                notify_user(uid, title, body, "info")
        log_audit("admin_broadcast_notification", None, None, details=title)
        db.session.commit()
        flash("Notifications sent.", "success")
        return redirect(url_for("admin.notifications"))
    voters = User.query.filter_by(role="voter").all()
    return render_template("admin/notifications.html", voters=voters)


@bp.route("/audit")
@login_required
def audit():
    logs = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(500).all()
    return render_template("admin/audit.html", logs=logs)


@bp.route("/login-history")
@login_required
def login_history():
    logs = LoginHistory.query.order_by(LoginHistory.created_at.desc()).limit(300).all()
    return render_template("admin/login_history.html", logs=logs)


@bp.route("/backup")
@login_required
def backup():
    from flask import send_file

    db_uri = current_app.config["SQLALCHEMY_DATABASE_URI"]
    path = db_uri.replace("sqlite:///", "")
    if not os.path.isfile(path):
        flash("Database file not found.", "danger")
        return redirect(url_for("admin.dashboard"))
    return send_file(path, as_attachment=True, download_name="voting_backup.db")


@bp.route("/verification-failures.csv")
@login_required
def report_verification_failures():
    rows = FaceVerificationLog.query.filter_by(success=False).order_by(FaceVerificationLog.created_at.desc()).limit(500).all()
    si = io.StringIO()
    w = csv.writer(si)
    w.writerow(["user_id", "election_id", "score", "created_at"])
    for r in rows:
        w.writerow([r.user_id, r.election_id, r.similarity_score, r.created_at.isoformat()])
    return Response(
        si.getvalue(),
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment;filename=verification_failures.csv"},
    )

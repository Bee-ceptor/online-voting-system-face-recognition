"""
Seed database with dummy data (7–8 sample records across voters, elections, candidates).
Run: python seed_data.py
"""
import os
import sys
from datetime import datetime, timedelta

from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app import create_app
from app.extensions import db
from app.models import (
    Candidate,
    Election,
    FaceImage,
    User,
    VoterProfile,
    Vote,
)


def main():
    app = create_app()
    with app.app_context():
        db.drop_all()
        db.create_all()

        admin = User(
            username="admin",
            email="admin@elections.gov",
            role="admin",
            is_active=True,
            is_approved=True,
            is_blocked=False,
        )
        admin.set_password("admin123")
        db.session.add(admin)

        voters_data = [
            ("voter1", "voter1@mail.com", "VID-1001", "Alice Johnson", "555-0101", "Female"),
            ("voter2", "voter2@mail.com", "VID-1002", "Bob Smith", "555-0102", "Male"),
            ("voter3", "voter3@mail.com", "VID-1003", "Carol Davis", "555-0103", "Female"),
            ("voter4", "voter4@mail.com", "VID-1004", "David Wilson", "555-0104", "Male"),
            ("voter5", "voter5@mail.com", "VID-1005", "Eva Martinez", "555-0105", "Female"),
            ("voter6", "voter6@mail.com", "VID-1006", "Frank Lee", "555-0106", "Male"),
            ("voter7", "voter7@mail.com", "VID-1007", "Grace Kim", "555-0107", "Female"),
        ]

        users = []
        for u, em, vid, name, phone, gender in voters_data:
            user = User(
                username=u,
                email=em,
                role="voter",
                is_active=True,
                is_approved=True,
                is_blocked=False,
            )
            user.set_password("voter123")
            db.session.add(user)
            db.session.flush()
            db.session.add(
                VoterProfile(
                    user_id=user.id,
                    voter_id=vid,
                    full_name=name,
                    phone=phone,
                    gender=gender,
                    face_enrollment_status="complete",
                )
            )
            users.append(user)

        db.session.flush()

        now = datetime.utcnow()
        e1 = Election(
            title="Student Council 2026",
            description="Annual student council elections for academic year 2026.",
            start_at=now - timedelta(days=1),
            end_at=now + timedelta(days=5),
            is_active=True,
            is_closed=False,
            single_candidate_choice=True,
            ballot_published=True,
            results_published=True,
            results_hidden=False,
        )
        e2 = Election(
            title="Department Representative",
            description="Choose your department representative.",
            start_at=now + timedelta(days=10),
            end_at=now + timedelta(days=12),
            is_active=True,
            is_closed=False,
            single_candidate_choice=True,
            ballot_published=True,
            results_published=False,
            results_hidden=True,
        )
        db.session.add_all([e1, e2])
        db.session.flush()

        cands = [
            Candidate(
                election_id=e1.id,
                name="Avery Chen",
                symbol="Star",
                party_or_department="Science",
                photo_path=None,
            ),
            Candidate(
                election_id=e1.id,
                name="Jordan Rivera",
                symbol="Tree",
                party_or_department="Arts",
                photo_path=None,
            ),
            Candidate(
                election_id=e1.id,
                name="Sam Patel",
                symbol="Wave",
                party_or_department="Engineering",
                photo_path=None,
            ),
            Candidate(
                election_id=e2.id,
                name="Morgan Blake",
                symbol="Shield",
                party_or_department="CS",
                photo_path=None,
            ),
            Candidate(
                election_id=e2.id,
                name="Riley Fox",
                symbol="Flame",
                party_or_department="Mathematics",
                photo_path=None,
            ),
        ]
        for c in cands:
            db.session.add(c)

        db.session.flush()

        upload_dir = os.path.join(os.path.dirname(__file__), "app", "static", "uploads", "faces")
        os.makedirs(upload_dir, exist_ok=True)
        for u in users:
            rel = f"uploads/faces/seed_user_{u.id}.png"
            abs_path = os.path.join(os.path.dirname(__file__), "app", "static", rel)
            Image.new("RGB", (224, 224), color=(40 + (u.id % 5) * 30, 60, 90)).save(abs_path)
            db.session.add(
                FaceImage(
                    user_id=u.id,
                    file_path=rel,
                    is_clear=True,
                    enrollment_marked_by_admin=True,
                )
            )

        # Sample votes for election 1 (first 3 voters vote for candidates 1–3)
        for i, u in enumerate(users[:3]):
            db.session.add(
                Vote(
                    voter_user_id=u.id,
                    election_id=e1.id,
                    candidate_id=cands[i].id,
                    face_verified=True,
                    verification_score=0.85,
                )
            )

        db.session.commit()
        print("Seed complete.")
        print("  Admin: username=admin  password=admin123")
        print("  Voters: voter1..voter7  password=voter123")
        print("  Face images: placeholder paths — upload real images via UI for verification tests.")


if __name__ == "__main__":
    main()

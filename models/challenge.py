from datetime import datetime
from models import db
from utils.flag_hmac import generate_hmac_flag
from sqlalchemy.dialects.mysql import MEDIUMBLOB


class SolvePDF(db.Model):
    """Private attachment, intentionally separate from public challenge files."""
    __tablename__ = 'solve_pdfs'
    challenge_id = db.Column(db.Integer, db.ForeignKey('challenges.id', ondelete='CASCADE'), primary_key=True)
    content = db.deferred(db.Column(db.LargeBinary().with_variant(MEDIUMBLOB(), 'mysql', 'mariadb'), nullable=False))


class Challenge(db.Model):
    """Challenge model for CTF problems"""
    __tablename__ = 'challenges'
    CATEGORIES = ('Web', 'Local')
    solve_pdf = db.relationship(SolvePDF, uselist=False, cascade='all, delete-orphan')
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, index=True)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(50), nullable=False, index=True)
    
    # Challenge content
    flag = db.Column(db.String(255), nullable=False)
    flag_case_sensitive = db.Column(db.Boolean, default=True)
    
    # Files and resources
    files = db.Column(db.Text)  # JSON array of file URLs
    images = db.Column(db.Text)  # JSON array of image URLs for display
    hints = db.Column(db.Text)  # JSON array of hints
    connection_info = db.Column(db.String(500))  # Connection info (nc host:port, URLs, etc.)
    
    # Docker container settings
    docker_enabled = db.Column(db.Boolean, default=False)
    docker_image = db.Column(db.String(256))  # Docker image:tag to use
    docker_connection_info = db.Column(db.String(512))  # Template with {host} {port} placeholders
    # Path inside container where the flag file should be written (e.g. /flag.txt)
    docker_flag_path = db.Column(db.String(256), nullable=True)
    # Monitoring
    
    # Scoring
    initial_points = db.Column(db.Integer, nullable=False, default=500)
    minimum_points = db.Column(db.Integer, nullable=False, default=50)
    decay_solves = db.Column(db.Integer, nullable=False, default=30)  # Solves for min points
    
    # Challenge state
    is_visible = db.Column(db.Boolean, default=True)
    is_enabled = db.Column(db.Boolean, default=True)  # Temporarily disable challenge
    is_dynamic = db.Column(db.Boolean, default=True)  # Use dynamic scoring
    
    # Metadata
    author = db.Column(db.String(100))
    difficulty = db.Column(db.String(20))  # easy, medium, hard
    max_attempts = db.Column(db.Integer, default=0)  # Max attempts per user (0=unlimited)
    
    # Timestamps
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relationships
    submissions = db.relationship('Submission', backref='challenge', lazy='dynamic', 
                                cascade='all, delete-orphan')
    solves = db.relationship('Solve', backref='challenge', lazy='dynamic', 
                           cascade='all, delete-orphan')
    
    def get_current_points(self):
        """Calculate current points based on number of solves"""
        from services.scoring import ScoringService

        return ScoringService.calculate_dynamic_points(self)

    def get_solves_count(self):
        """Get the number of participant solves for this challenge."""
        return self.participant_solves().count()

    def participant_solves(self):
        """Query the challenge's solves that count toward scoring."""
        from models.submission import Solve
        from models.user import User

        admin_ids = [user.id for user in User.current_admins()]
        return self.solves.filter(Solve.user_id.isnot(None), Solve.user_id.not_in(admin_ids))
    
    def get_submissions_count(self):
        """Get total number of submissions"""
        return self.submissions.count()
    
    def has_generated_flag(self, flags):
        """Recognize a Docker flag seed while preserving explicitly configured static flags."""
        import re

        return (
            self.docker_enabled
            and re.fullmatch(r'[^{]*\{[0-9a-f]{48}\}', self.flag or '') is not None
            and not any(flag.flag_label == 'Primary Flag' and flag.flag_value == self.flag for flag in flags)
        )

    def check_flag(self, submitted_flag, user_id=None):
        """Check if submitted flag is correct (checks all flags for this challenge)
        
        Args:
            submitted_flag: The flag string submitted by the user
            user_id: Optional user_id for dynamic flag validation
        
        Returns:
            Flag object if match found, True for legacy flags, or None if no match
        """
        import hmac
        import re
        from models.branching import ChallengeFlag
        
        # Get all flags for this challenge
        flags = ChallengeFlag.query.filter_by(challenge_id=self.id).all()
        generated_flag = self.has_generated_flag(flags)
        
        # Check configured flags.
        for flag in () if generated_flag else flags:
            if flag.check_flag(submitted_flag):
                return flag  # Return the matching flag object
        
        # Check dynamic flags if docker is enabled
        if self.docker_enabled and user_id:
            from services.container_manager import dynamic_flag_prefix

            case_sens = getattr(self, 'flag_case_sensitive', True)
            expected = generate_hmac_flag(self.id, None, user_id, dynamic_flag_prefix(self))
            submitted = submitted_flag.strip()
            if not case_sens:
                expected = expected.lower()
                submitted = submitted.lower()
            flag_matched = hmac.compare_digest(expected.encode(), submitted.encode())

            # Legacy flags used a base64 payload in place of the 64-digit hex digest.
            if not flag_matched and not re.fullmatch(r'[^{]*\{[0-9a-fA-F]{64}\}', submitted):
                from services.cache import cache_service

                cache_key = f"dynamic_flag_mapping:{self.id}:user_{user_id}"
                cached_flag = cache_service.get(cache_key)
                if cached_flag:
                    flag_matched = submitted_flag == cached_flag
                    if not flag_matched and not case_sens:
                        flag_matched = submitted_flag.lower() == cached_flag.lower()

            if flag_matched:
                # Downstream scoring expects a flag-like object.
                class _DynamicFlagMatch:
                    def __init__(self, value, case_sensitive):
                        self.id = None
                        self.is_regex = False
                        self.is_case_sensitive = case_sensitive
                        self.flag_value = value
                        self.points_override = None
                        self.flag_label = None

                return _DynamicFlagMatch(submitted_flag, case_sens)

        # Legacy support: check old flag column if no flags defined
        if not generated_flag and not flags and self.flag:
            if self.flag_case_sensitive:
                if submitted_flag == self.flag:
                    return True
            else:
                if submitted_flag.lower() == self.flag.lower():
                    return True
        
        return None
    
    def is_solved_by_user(self, user_id):
        """Check if challenge is solved by user"""
        return self.solves.filter_by(user_id=user_id).first() is not None

    def is_visible_to_user(self, user_id):
        """Every published challenge is open to every participant (callers check is_enabled)."""
        return bool(self.is_visible)

    def to_dict(self, include_flag=False, include_solves=True):
        """Convert challenge to dictionary"""
        data = {
            'id': self.id,
            'name': self.name,
            'description': self.description,
            'category': self.category,
            'points': self.get_current_points(),
            'initial_points': self.initial_points,
            'minimum_points': self.minimum_points,
            'is_visible': self.is_visible,
            'is_dynamic': self.is_dynamic,
            'author': self.author,
            'difficulty': self.difficulty,
            'connection_info': self.connection_info,
            'files': self.files,
            'hints': self.hints,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            # Docker fields
            'docker_enabled': self.docker_enabled,
            'docker_image': self.docker_image,
            'docker_connection_info': self.docker_connection_info,
            'docker_flag_path': self.docker_flag_path,
        }
        
        if include_solves:
            data['solves'] = self.get_solves_count()
            data['submissions'] = self.get_submissions_count()
        
        if include_flag:
            data['flag'] = self.flag
            data['flag_case_sensitive'] = self.flag_case_sensitive
        
        return data
    
    def __repr__(self):
        return f'<Challenge {self.name}>'

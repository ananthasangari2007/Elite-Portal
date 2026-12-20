"""
Elite Portal — Models Package
All models are imported here for SQLAlchemy discovery and Flask-Migrate.
"""

# Legacy models (retained for backward compatibility)
from app.models.user import User, PasswordResetToken, StudentEmailAuthorization
from app.models.task import Task
from app.models.point_transaction import PointTransaction
from app.models.point_rule import PointRule
from app.models.submission import Submission
from app.models.support_message import SupportMessage
from app.models.elite_sprint import EliteSprintBid, EliteSprintSession

# New Elite Portal models
from app.models.domain import (
    Domain,
    DomainAssignment,
    StudentDomainEnrollment,
    LearningDay,
    LearningMaterial,
    ContentCompletion,
)
from app.models.assessment import (
    Assessment,
    AssessmentQuestion,
    AssessmentOption,
    TestCase,
    AssessmentAttempt,
    AssessmentAnswer,
    CodingSubmission,
    AssessmentAuthorization,
)
from app.models.platform import (
    EliteTask,
    TaskEvidence,
    PointLedger,
    PointAdjustmentRequest,
    Appeal,
    StudentRequest,
    RequestMessage,
    Announcement,
    Notification,
    AuditLog,
    SystemSetting,
    GradingHistory,
    StoredFile,
)
from app.models.practice import (
    PracticeQuestion,
    PracticeTestCase,
    PracticeSubmission,
)
from app.models.preference import UserPreference
from app.models.slot import ExamSlot, SlotBooking

__all__ = [
    "UserPreference", "ExamSlot", "SlotBooking",
    "User", "PasswordResetToken", "StudentEmailAuthorization",
    "Task", "PointTransaction", "PointRule", "Submission",
    "SupportMessage", "EliteSprintBid", "EliteSprintSession",
    "Domain", "DomainAssignment", "StudentDomainEnrollment",
    "LearningDay", "LearningMaterial", "ContentCompletion",
    "Assessment", "AssessmentQuestion", "AssessmentOption",
    "TestCase", "AssessmentAttempt", "AssessmentAnswer", "CodingSubmission",
    "AssessmentAuthorization",
    "EliteTask", "TaskEvidence", "PointLedger", "PointAdjustmentRequest",
    "Appeal", "StudentRequest", "RequestMessage",
    "Announcement", "Notification", "AuditLog", "SystemSetting",
    "GradingHistory", "StoredFile",
    "PracticeQuestion", "PracticeTestCase", "PracticeSubmission",
]


def _cleanup_deleted_asset(mapper, connection, target):
    file_key = getattr(target, "file_key", None)
    if not file_key:
        return
    try:
        from app.services.storage import delete_file

        delete_file(file_key)
    except Exception:
        pass


from sqlalchemy import event as _sa_event  # noqa: E402

_sa_event.listen(TaskEvidence, "after_delete", _cleanup_deleted_asset)
_sa_event.listen(LearningMaterial, "after_delete", _cleanup_deleted_asset)

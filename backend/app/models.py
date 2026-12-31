"""ORM models.

Alembic imports this module so that every model is registered on Base.metadata.
"""

import uuid
from datetime import date, datetime
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID, ExcludeConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.rooms import (
    AMENITY_CODES,
    CAPACITY_MAX,
    CAPACITY_MIN,
    HQ_ROOM_ID,
    MAX_AMENITIES,
    ROOM_DESCRIPTION_MAX_LENGTH,
    ROOM_NAME_MAX_LENGTH,
)

__all__ = [
    "AuthSession",
    "Base",
    "Booking",
    "BookingStatus",
    "CalendarSyncRecord",
    "Employee",
    "LoginThrottle",
    "MeetingItem",
    "MeetingWorkspace",
    "Room",
]


class EmployeeRole(StrEnum):
    EMPLOYEE = "employee"
    ADMIN = "admin"


class Employee(Base):
    """A person who can use the system.

    Identity is deliberately independent of how the person signs in.
    password_hash is only used by email-and-password login and is NULL for an
    employee who has no local password (for example, a future SSO-only account).
    """

    __tablename__ = "employees"
    __table_args__ = (
        # Emails are stored lowercase so uniqueness is case-insensitive.
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        CheckConstraint("role IN ('employee', 'admin')", name="role_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    full_name: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text, unique=True)
    password_hash: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    # 'employee' or 'admin' (migration 0012). Never set from a request: registration and
    # every API route leave the default; only scripts/admin_role.py changes it. Read from
    # this row on every request, so a revoked role ends at the next request.
    role: Mapped[str] = mapped_column(
        Text, server_default=text("'employee'"), default=EmployeeRole.EMPLOYEE
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AuthSession(Base):
    """A signed-in browser session.

    The browser holds a random token in a cookie; only its SHA-256 hash is
    stored here, so a leaked database cannot be used to impersonate anyone.
    Deleting the row signs the session out immediately.
    """

    __tablename__ = "auth_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    employee_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("employees.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class LoginThrottle(Base):
    """A login-attempt counter for one source IP or one email address.

    Kept in the database so every API process shares it. Only an HMAC-SHA256 of
    the key is stored (never the IP or email itself; see app/auth/throttle.py), and
    rows disappear once their window has passed.
    """

    __tablename__ = "login_throttles"

    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    attempts: Mapped[int] = mapped_column(Integer)


_AMENITY_ARRAY = ", ".join(f"'{code}'" for code in AMENITY_CODES)


class Room(Base):
    """A bookable room (migration 0006).

    capacity is NULL ("unknown") only for the migration-seeded HQ room, until an admin
    configures it; every other room has a capacity from 1 to 500, enforced here.
    Rooms are deactivated, never deleted, once bookings refer to them.
    """

    __tablename__ = "rooms"
    __table_args__ = (
        CheckConstraint(
            f"char_length(btrim(name)) BETWEEN 1 AND {ROOM_NAME_MAX_LENGTH}",
            name="name_not_blank",
        ),
        # Stored names are already trimmed (the API strips them), so names that differ
        # only by surrounding spaces cannot sit side by side under uq_rooms_lower_name.
        CheckConstraint("name = btrim(name)", name="name_trimmed"),
        CheckConstraint(
            f"(capacity IS NOT NULL AND capacity BETWEEN {CAPACITY_MIN} AND {CAPACITY_MAX})"
            f" OR (capacity IS NULL AND id = '{HQ_ROOM_ID}')",
            name="capacity_valid",
        ),
        CheckConstraint(
            f"description IS NULL OR char_length(description) <= {ROOM_DESCRIPTION_MAX_LENGTH}",
            name="description_length",
        ),
        # A fixed whitelist by array containment: no subquery, which CHECK forbids.
        CheckConstraint(
            f"amenities <@ ARRAY[{_AMENITY_ARRAY}]::text[]"
            f" AND cardinality(amenities) <= {MAX_AMENITIES}"
            " AND coalesce(array_ndims(amenities), 1) = 1",
            name="amenities_valid",
        ),
        Index("uq_rooms_lower_name", text("lower(name)"), unique=True),
        Index("ix_rooms_amenities", "amenities", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(Text)
    capacity: Mapped[int | None] = mapped_column(Integer)
    description: Mapped[str | None] = mapped_column(Text)
    amenities: Mapped[list[str]] = mapped_column(
        ARRAY(Text), server_default=text("'{}'"), default=list
    )
    is_active: Mapped[bool] = mapped_column(Boolean, server_default=text("true"), default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


ATTENDEE_COUNT_MAX = CAPACITY_MAX


class BookingStatus(StrEnum):
    CONFIRMED = "confirmed"
    CANCELLED = "cancelled"


CANCEL_REASON_MIN_LENGTH = 3
CANCEL_REASON_MAX_LENGTH = 300


TITLE_MAX_LENGTH = 200


class Booking(Base):
    """A reservation of one room for the half-open interval [start_at, end_at).

    Times are stored in UTC. Cancelling sets status to 'cancelled'; rows are never
    deleted. room_id defaults to the HQ room, so code that does not know about rooms
    (V1) keeps working. attendee_count is NULL when unknown (every V1 booking).
    """

    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("end_at > start_at", name="end_after_start"),
        CheckConstraint("status IN ('confirmed', 'cancelled')", name="status_valid"),
        CheckConstraint(
            f"char_length(btrim(title)) BETWEEN 1 AND {TITLE_MAX_LENGTH}", name="title_not_blank"
        ),
        CheckConstraint(
            f"attendee_count IS NULL OR attendee_count BETWEEN 1 AND {ATTENDEE_COUNT_MAX}",
            name="attendee_count_valid",
        ),
        # An admin cancellation (0012) names the admin and a reason, together, and only
        # on a cancelled booking. Both NULL for every other booking.
        CheckConstraint(
            "(cancelled_by IS NULL AND cancel_reason IS NULL) OR (status = 'cancelled'"
            " AND cancelled_by IS NOT NULL AND cancel_reason IS NOT NULL"
            f" AND char_length(btrim(cancel_reason)) BETWEEN {CANCEL_REASON_MIN_LENGTH}"
            f" AND {CANCEL_REASON_MAX_LENGTH})",
            name="admin_cancellation_valid",
        ),
        # The guarantee that a room is never double-booked. PostgreSQL rejects any
        # confirmed booking whose time range overlaps another confirmed one in the
        # same room, even when two requests arrive at the same moment. '[)' makes the
        # range half-open, so one booking may end exactly when the next begins, and the
        # WHERE clause means a cancelled booking no longer blocks its slot. uuid
        # equality inside a GiST index needs the btree_gist extension (migration 0005).
        ExcludeConstraint(
            (text("room_id"), "="),
            (text("tstzrange(start_at, end_at, '[)')"), "&&"),
            where=text("status = 'confirmed'"),
            using="gist",
            name="ex_bookings_room_no_overlap",
        ),
        Index("ix_bookings_employee_id_start_at", "employee_id", "start_at"),
        Index("ix_bookings_room_id_start_at", "room_id", "start_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    # RESTRICT: booking history must not vanish with an employee; deactivate instead.
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id", ondelete="RESTRICT"))
    # RESTRICT: a room with bookings is deactivated, never deleted.
    room_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("rooms.id", ondelete="RESTRICT"), server_default=text(f"'{HQ_ROOM_ID}'")
    )
    attendee_count: Mapped[int | None] = mapped_column(Integer)
    title: Mapped[str] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    start_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(
        Text, server_default=text("'confirmed'"), default=BookingStatus.CONFIRMED
    )
    # Set only when an admin cancelled the booking on the booker's behalf (0012).
    cancelled_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT")
    )
    cancel_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CalendarSyncRecord(Base):
    """Where one booking's Google Calendar event stands (design G1.5, app.calendar_sync).

    One row per booking that sync has touched, kept for the booking's whole life:
    bookings are never deleted (a cancellation only changes their status, and the
    foreign keys to them RESTRICT), so a cancelled booking's row records whether its
    event is gone yet. RESTRICT here too: a booking with a sync record cannot be
    deleted by hand without first deciding what happens to its event.

    desired: what Google should hold, "present" (confirmed) or "absent" (cancelled).
    state: "pending" (work to do, possibly after a backoff), "synced" (Google matches
    desired at this revision) or "failed" (attempts used up, or an error retrying
    cannot fix; a manual retry starts again).
    revision: +1 whenever desired changes, so a worker that started on an older
    revision never marks the newer one done.
    lease_token/lease_expires_at: the one process working on this row. A lease that
    has expired (its process stopped or hung) can be taken over.
    """

    __tablename__ = "calendar_sync"
    __table_args__ = (
        CheckConstraint("desired IN ('present', 'absent')", name="desired_valid"),
        CheckConstraint("state IN ('pending', 'synced', 'failed')", name="state_valid"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint("attempts >= 0", name="attempts_not_negative"),
        CheckConstraint(
            "(lease_token IS NULL) = (lease_expires_at IS NULL)", name="lease_complete"
        ),
        CheckConstraint(
            "last_error IS NULL OR char_length(last_error) <= 300", name="last_error_length"
        ),
        # The worker's only scan: due work, expired leases and verification checks,
        # oldest first. The predicate matches all three arms of the claim query, so the
        # planner can use it. Synced and failed rows stay out of it.
        Index(
            "ix_calendar_sync_due",
            "next_attempt_at",
            postgresql_where=text(
                "state = 'pending' OR lease_expires_at IS NOT NULL"
                " OR verify_absent_until IS NOT NULL"
            ),
        ),
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bookings.id", ondelete="RESTRICT"), primary_key=True
    )
    desired: Mapped[str] = mapped_column(Text)
    state: Mapped[str] = mapped_column(Text, server_default=text("'pending'"), default="pending")
    revision: Mapped[int] = mapped_column(Integer, server_default=text("1"), default=1)
    attempts: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # A short, safe reason (Google's error code or an exception type), never a token
    # or the event's content.
    last_error: Mapped[str | None] = mapped_column(Text)
    lease_token: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # F3 (migration 0011): until when a deletion is checked again, because a create's
    # outcome was unknown and Google may still commit it. NULL almost always.
    verify_absent_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AuditAction(StrEnum):
    ROOM_CREATE = "room.create"
    ROOM_UPDATE = "room.update"
    ROOM_DEACTIVATE = "room.deactivate"
    ROOM_ACTIVATE = "room.activate"
    BOOKING_CANCEL = "booking.cancel"
    ROLE_GRANT = "role.grant"
    ROLE_REVOKE = "role.revoke"


_AUDIT_ACTIONS = ", ".join(f"'{action.value}'" for action in AuditAction)


class AdminAudit(Base):
    """One privileged action (migration 0012): who, what, which record, when and why.

    Append-only: a database trigger refuses UPDATE and DELETE. actor_id is the acting
    admin; it is NULL only for a role change made by the owner's operator tool
    (scripts/admin_role.py), which must record a reason. detail holds the changed
    field names and their new (and old) values: never passwords, tokens or sessions.
    """

    __tablename__ = "admin_audit"
    __table_args__ = (
        CheckConstraint(f"action IN ({_AUDIT_ACTIONS})", name="action_valid"),
        CheckConstraint("target_type IN ('room', 'booking', 'employee')", name="target_type_valid"),
        CheckConstraint(
            f"reason IS NULL OR char_length(reason) <= {CANCEL_REASON_MAX_LENGTH}",
            name="reason_length",
        ),
        CheckConstraint(
            "actor_id IS NOT NULL OR (action IN ('role.grant', 'role.revoke')"
            " AND reason IS NOT NULL)",
            name="actor_present",
        ),
        CheckConstraint("jsonb_typeof(detail) = 'object'", name="detail_object"),
        Index("ix_admin_audit_created_at", "created_at"),
        Index("ix_admin_audit_target", "target_type", "target_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT")
    )
    action: Mapped[str] = mapped_column(Text)
    target_type: Mapped[str] = mapped_column(Text)
    target_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    reason: Mapped[str | None] = mapped_column(Text)
    detail: Mapped[dict[str, object]] = mapped_column(
        JSONB, server_default=text("'{}'::jsonb"), default=dict
    )


NOTES_MAX_LENGTH = 20_000
ITEM_TEXT_MAX_LENGTH = 500
MAX_ITEMS_PER_KIND = 100


class ItemKind(StrEnum):
    AGENDA = "agenda"
    DECISION = "decision"
    ACTION = "action"


class ItemState(StrEnum):
    OPEN = "open"
    DONE = "done"  # an agenda item discussed, an action item completed
    DROPPED = "dropped"  # an action item its booker decided not to do


class MeetingWorkspace(Base):
    """The private workspace of one booking (migration 0013): its notes.

    One row per booking, created by the first write and never by a read. Only the
    booking's owner reads or writes it; no route gives it to anyone else, an Office
    Administrator included. version counts saves of the notes: a save names the
    version it was typed over and is refused if that is no longer the current one.
    RESTRICT: bookings are never deleted, and a workspace must not vanish with one.
    """

    __tablename__ = "meeting_workspaces"
    __table_args__ = (
        CheckConstraint(f"char_length(notes) <= {NOTES_MAX_LENGTH}", name="notes_length"),
        CheckConstraint("version >= 0", name="version_valid"),
    )

    booking_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("bookings.id", ondelete="RESTRICT"), primary_key=True
    )
    notes: Mapped[str] = mapped_column(Text, server_default=text("''"), default="")
    version: Mapped[int] = mapped_column(Integer, server_default=text("0"), default=0)
    notes_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class MeetingItem(Base):
    """An agenda item, a decision or an action item of a workspace (migration 0013).

    id is chosen by the client, so sending the same creation twice makes one row.
    Only an action item can have an assignee or a due date; the assignee is the one
    other employee who may see the item (the item alone, never the workspace).
    done_at is set exactly while state is 'done'.
    """

    __tablename__ = "meeting_items"
    __table_args__ = (
        CheckConstraint("kind IN ('agenda', 'decision', 'action')", name="kind_valid"),
        CheckConstraint(
            f"char_length(btrim(text)) BETWEEN 1 AND {ITEM_TEXT_MAX_LENGTH}", name="text_not_blank"
        ),
        CheckConstraint(
            "(kind = 'agenda' AND state IN ('open', 'done'))"
            " OR (kind = 'decision' AND state = 'open')"
            " OR (kind = 'action' AND state IN ('open', 'done', 'dropped'))",
            name="state_valid",
        ),
        CheckConstraint(
            "kind = 'action' OR (assignee_id IS NULL AND due_on IS NULL)",
            name="action_fields_only_on_actions",
        ),
        CheckConstraint("(state = 'done') = (done_at IS NOT NULL)", name="done_at_matches_state"),
        CheckConstraint("position >= 0", name="position_valid"),
        Index("ix_meeting_items_booking_kind_position", "booking_id", "kind", "position"),
        Index(
            "ix_meeting_items_assignee_id",
            "assignee_id",
            postgresql_where=text("assignee_id IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    booking_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("meeting_workspaces.booking_id", ondelete="RESTRICT")
    )
    kind: Mapped[str] = mapped_column(Text)
    position: Mapped[int] = mapped_column(Integer)
    state: Mapped[str] = mapped_column(Text, server_default=text("'open'"), default=ItemState.OPEN)
    # Declared after every use of sqlalchemy's text() in this class body, which it shadows.
    text: Mapped[str] = mapped_column(Text)
    # RESTRICT: employees are deactivated, never deleted.
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("employees.id", ondelete="RESTRICT")
    )
    due_on: Mapped[date | None] = mapped_column(Date)
    done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

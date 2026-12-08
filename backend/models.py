from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timezone

db = SQLAlchemy()


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(100), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)


class ChatHistory(db.Model):
    __table_args__ = (
        db.Index("ix_chat_history_user_created_at", "user_id", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey("user.id"),
        nullable=False
    )

    document_name = db.Column(
        db.String(255),
        nullable=False
    )

    question = db.Column(
        db.Text,
        nullable=False
    )

    answer = db.Column(
        db.Text,
        nullable=False
    )

    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc)
    )


class Conversation(db.Model):
    __table_args__ = (
        db.Index("ix_conversation_user_updated_at", "user_id", "updated_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    title = db.Column(db.String(160), nullable=False, default="New chat")
    document_names = db.Column(db.JSON, nullable=False, default=list)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    messages = db.relationship(
        "Message",
        back_populates="conversation",
        cascade="all, delete-orphan",
        order_by="(Message.created_at, Message.id)",
    )


class Message(db.Model):
    __table_args__ = (
        db.Index("ix_message_conversation_created_at", "conversation_id", "created_at"),
    )

    id = db.Column(db.Integer, primary_key=True)
    conversation_id = db.Column(db.Integer, db.ForeignKey("conversation.id", ondelete="CASCADE"), nullable=False)
    reply_to_id = db.Column(db.Integer, db.ForeignKey("message.id", ondelete="SET NULL"), nullable=True)
    role = db.Column(db.String(16), nullable=False)
    content = db.Column(db.Text, nullable=False, default="")
    status = db.Column(db.String(16), nullable=False, default="complete")
    action = db.Column(db.String(32), nullable=True)
    provider = db.Column(db.String(16), nullable=True)
    sources = db.Column(db.JSON, nullable=False, default=list)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

    conversation = db.relationship("Conversation", back_populates="messages")
    reply_to = db.relationship("Message", remote_side=[id], foreign_keys=[reply_to_id], uselist=False)


class DocumentAnalysisCache(db.Model):
    __table_args__ = (
        db.UniqueConstraint(
            "user_id", "document_name", "content_hash", "analysis_type", "model_name",
            name="uq_analysis_cache_source_settings",
        ),
        db.Index("ix_analysis_cache_user_document", "user_id", "document_name"),
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id", ondelete="CASCADE"), nullable=False)
    document_name = db.Column(db.String(255), nullable=False)
    content_hash = db.Column(db.String(64), nullable=False)
    analysis_type = db.Column(db.String(40), nullable=False)
    model_name = db.Column(db.String(100), nullable=False)
    result = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))

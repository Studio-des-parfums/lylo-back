from sqlalchemy import Boolean, Column, Date, DateTime, ForeignKey, Integer, String, JSON, Table, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database.connection import Base


class Customer(Base):
    __tablename__ = "customers"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String(100))
    last_name = Column(String(100))
    email = Column(String(255), unique=True, index=True)
    phone = Column(String(50))
    days_available = Column(String(50), default="0")
    sessions_available = Column(String(50), default="0")
    max_date = Column(Date, nullable=True)


class TeamMember(Base):
    __tablename__ = "teams"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String(100))
    last_name = Column(String(100))
    email = Column(String(255), unique=True, index=True)
    phone = Column(String(50))


class Participant(Base):
    __tablename__ = "participants"

    id = Column(Integer, primary_key=True, index=True)
    first_name = Column(String(100), nullable=True)
    last_name = Column(String(100), nullable=True)
    email = Column(String(255), unique=True, index=True, nullable=True)
    phone = Column(String(50), nullable=True)
    gender = Column(String(30), nullable=True)
    age = Column(String(30), nullable=True)
    has_allergies = Column(String(10), nullable=True)
    allergies = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Printer(Base):
    __tablename__ = "printers"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100))
    location = Column(String(100))
    ip = Column(String(50))
    port = Column(Integer, default=9100)
    protocol = Column(String(20), default="printnode")  # printnode | cups | raw
    cups_name = Column(String(100), nullable=True)
    printnode_id = Column(Integer, nullable=True)
    is_active = Column(Boolean, default=True)


question_group_links = Table(
    "question_group_links",
    Base.metadata,
    Column("question_id", Integer, ForeignKey("questions.id", ondelete="CASCADE"), primary_key=True),
    Column("group_id", Integer, ForeignKey("question_groups.id", ondelete="CASCADE"), primary_key=True),
    UniqueConstraint("question_id", "group_id", name="uq_question_group_links_question_group"),
)


class Question(Base):
    __tablename__ = "questions"

    id = Column(Integer, primary_key=True, index=True)
    text = Column(Text, nullable=False)
    language = Column(String(10), nullable=False)  # fr, en, es, de, ar, ru
    is_active = Column(Boolean, default=True)
    # Relie entre elles les variantes de langue d'une même question logique (générées par
    # traduction automatique depuis le français) — null pour les questions créées avant
    # l'introduction de la traduction automatique.
    translation_group_id = Column(String(36), nullable=True, index=True)

    choices = relationship("QuestionChoice", back_populates="question", cascade="all, delete-orphan")
    groups = relationship("QuestionGroup", secondary=question_group_links, back_populates="questions")


class Brand(Base):
    __tablename__ = "brands"

    slug = Column(String(20), primary_key=True)
    name = Column(String(100), nullable=False)
    is_active = Column(Boolean, nullable=False, default=True, server_default="true")
    # Coffret de notes du dashboard SDP (id externe, pas de FK) ; NULL = tous les coffrets
    coffret_id = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class QuestionGroup(Base):
    __tablename__ = "question_groups"
    __table_args__ = (UniqueConstraint("brand", "name", name="uq_question_groups_brand_name"),)

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), nullable=False)
    # Un seul groupe actif par marque (index unique partiel, cf. migration a1b2c3d4e5f7)
    brand = Column(
        String(20), ForeignKey("brands.slug", onupdate="CASCADE", ondelete="RESTRICT"),
        nullable=False, default="lylo", server_default="lylo", index=True,
    )
    is_active = Column(Boolean, default=True)
    # Format de réponse (cf. app/core/answer_format.py)
    positive_label = Column(JSONB, nullable=True)  # {langue: libellé}, NULL = défaut (JSONB : DISTINCT)
    negative_label = Column(JSONB, nullable=True)
    positive_count = Column(Integer, nullable=False, default=2, server_default="2")
    positive_justify = Column(Boolean, nullable=False, default=True, server_default="true")
    negative_count = Column(Integer, nullable=False, default=2, server_default="2")
    negative_justify = Column(Boolean, nullable=False, default=True, server_default="true")

    questions = relationship("Question", secondary=question_group_links, back_populates="groups")


class QuestionChoice(Base):
    __tablename__ = "question_choices"

    id = Column(Integer, primary_key=True, index=True)
    question_id = Column(Integer, ForeignKey("questions.id"), nullable=False, index=True)
    text = Column(String(255), nullable=False)
    image_url = Column(String(500), nullable=True)
    language = Column(String(10), nullable=False)  # fr, en, es, de, ar, ru
    # Relie entre eux les choix traduits d'un même choix logique (sur les questions sœurs
    # d'un translation_group_id) — permet de répercuter une image uploadée après coup.
    translation_group_id = Column(String(36), nullable=True, index=True)

    question = relationship("Question", back_populates="choices")


class Ingredient(Base):
    __tablename__ = "ingredients"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    type = Column(String(20), nullable=False)       # top, heart, base
    category = Column(String(100), nullable=True)   # adult, enfant, etc.
    language = Column(String(10), nullable=False)   # fr, en
    description = Column(Text, nullable=True)
    intensity = Column(String(20), nullable=True)   # legere, moyenne, forte
    allergens = Column(JSON, nullable=True)         # null = LLM raisonne seul
    is_active = Column(Boolean, default=True)


class GeneratedFormula(Base):
    __tablename__ = "generated_formulas"

    id = Column(Integer, primary_key=True, index=True)
    reference = Column(String(20), unique=True, index=True, nullable=False)
    session_id = Column(String(100), index=True, nullable=False)
    profile = Column(String(100))
    formula_type = Column(String(20))
    brand = Column(String(20), nullable=True, default="lylo")
    source = Column(String(20), nullable=True, default="generated")  # generated | catalog
    catalog_brand = Column(String(100), nullable=True)
    catalog_perfume_name = Column(String(200), nullable=True)
    match_reason = Column(Text, nullable=True)
    top_notes = Column(JSON)
    heart_notes = Column(JSON)
    base_notes = Column(JSON)
    sizes = Column(JSON)
    customer_name = Column(String(200), nullable=True)
    customer_email = Column(String(255), nullable=True)
    customer_company = Column(String(200), nullable=True)
    customer_job_title = Column(String(150), nullable=True)
    # « masculin » / « féminin » (profil vocal) — civilité du mail ; NULL en mode quiz.
    customer_gender = Column(String(20), nullable=True)
    customer_first_name = Column(String(100), nullable=True)
    language = Column(String(10), nullable=True)
    perfume_name = Column(String(100), nullable=True)
    moodboard_notes_key = Column(String(64), nullable=True, index=True)
    moodboard_image_url = Column(String(500), nullable=True)
    input_mode = Column(String(20), nullable=True)
    # Parcours choisi : guided | discovery | free | reception. NULL pour les formules antérieures.
    session_mode = Column(String(20), nullable=True, index=True)
    participant_color = Column(String(30), nullable=True)
    participant_id = Column(Integer, ForeignKey("participants.id"), nullable=True, index=True)
    owner_type = Column(String(20), nullable=True)
    owner_team_id = Column(Integer, ForeignKey("teams.id"), nullable=True, index=True)
    owner_customer_id = Column(Integer, ForeignKey("customers.id"), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    participant = relationship("Participant")
    owner_team = relationship("TeamMember")
    owner_customer = relationship("Customer")


class ProjectLogo(Base):
    __tablename__ = "project_logo"

    id = Column(Integer, primary_key=True, index=True)
    image_url = Column(String(500), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class FormulaMoodboard(Base):
    __tablename__ = "formula_moodboards"

    id = Column(Integer, primary_key=True, index=True)
    notes_key = Column(String(64), unique=True, index=True, nullable=False)
    top_notes = Column(JSON, nullable=False)
    heart_notes = Column(JSON, nullable=False)
    base_notes = Column(JSON, nullable=False)
    image_url = Column(String(500), nullable=False)
    storage_key = Column(String(255), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

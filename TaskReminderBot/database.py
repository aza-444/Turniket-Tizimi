import logging
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import declarative_base, Mapped, mapped_column
from sqlalchemy import BigInteger, String, Boolean, DateTime, Text, func

from config import DATABASE_URL

engine = create_async_engine(DATABASE_URL, echo=False)
AsyncSessionLocal = async_sessionmaker(bind=engine, expire_on_commit=False, class_=AsyncSession)
Base = declarative_base()

class User(Base):
    __tablename__ = 'users'
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    username: Mapped[str] = mapped_column(String, nullable=True)
    full_name: Mapped[str] = mapped_column(String, nullable=True)
    language: Mapped[str] = mapped_column(String, default="uz")
    is_approved: Mapped[bool] = mapped_column(Boolean, default=False)
    xp: Mapped[int] = mapped_column(BigInteger, default=0)
    streak: Mapped[int] = mapped_column(BigInteger, default=0)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())

class Task(Base):
    __tablename__ = 'tasks'
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(BigInteger)
    title: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text)
    remind_date: Mapped[str] = mapped_column(String, nullable=True) # YYYY-MM-DD or None for daily
    remind_time: Mapped[str] = mapped_column(String) # format HH:MM
    priority: Mapped[str] = mapped_column(String, default="normal") # high, normal, low
    is_nagging: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String, default="pending") # pending, started, done, cancelled, deleted, postponed
    comment: Mapped[str] = mapped_column(Text, nullable=True)
    last_notified: Mapped[DateTime] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[DateTime] = mapped_column(DateTime(timezone=True), server_default=func.now())

async def init_db():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        logging.info("Database tables created.")

async def get_session() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session

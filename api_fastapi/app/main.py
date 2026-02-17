from fastapi import FastAPI
from dotenv import load_dotenv

from .db.base import Base
from .db.session import engine
from .routers.health import router as health_router
from .routers.docs import router as docs_router

##load_dotenv()  # reads env if present in runtime

load_dotenv("infra/.env", override=True)

app = FastAPI(title="PDF AI Actions API")

@app.on_event("startup")
def on_startup():
    # MVP: auto-create tables. Later: replace with Alembic migrations.
    Base.metadata.create_all(bind=engine)

app.include_router(health_router)
app.include_router(docs_router)
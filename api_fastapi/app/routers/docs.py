from fastapi import APIRouter, UploadFile, File, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from ..db.session import get_db
from ..db.models import Document, Version
from ..services.storage import ensure_bucket, put_object, get_object_bytes

router = APIRouter()

@router.post("/upload")
async def upload(file: UploadFile = File(...), db: Session = Depends(get_db)):
    if file.content_type != "application/pdf":
        raise HTTPException(status_code=400, detail="Only PDF supported for now")

    ensure_bucket()
    data = await file.read()

    # 1) create Document
    doc = Document(filename=file.filename, content_type=file.content_type)
    db.add(doc)
    db.flush()  # assigns doc.id

    # 2) create Version 1 + store PDF bytes in MinIO
    version_number = 1
    storage_key = f"docs/{doc.id}/v{version_number}.pdf"
    put_object(storage_key, data, content_type=file.content_type)

    ver = Version(document_id=doc.id, version_number=version_number, storage_key=storage_key)
    db.add(ver)
    db.flush()  # assigns ver.id

    # 3) set current_version_id
    doc.current_version_id = ver.id

    db.commit()
    return {"doc_id": doc.id, "version": version_number}

@router.get("/docs/{doc_id}/latest")
def latest(doc_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc or not doc.current_version_id:
        raise HTTPException(status_code=404, detail="Document not found")

    ver = db.query(Version).filter(Version.id == doc.current_version_id).first()
    if not ver:
        raise HTTPException(status_code=404, detail="Latest version not found")

    pdf_bytes = get_object_bytes(ver.storage_key)
    return Response(content=pdf_bytes, media_type="application/pdf")

@router.get("/docs/{doc_id}/versions")
def versions(doc_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == doc_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")

    vers = (
        db.query(Version)
        .filter(Version.document_id == doc_id)
        .order_by(Version.version_number.asc())
        .all()
    )

    return {
        "doc_id": doc_id,
        "current_version_id": doc.current_version_id,
        "versions": [
            {
                "version_id": v.id,
                "version_number": v.version_number,
                "storage_key": v.storage_key,
                "created_at": v.created_at.isoformat(),
            }
            for v in vers
        ],
    }

@router.get("/documents")
def list_documents(db: Session = Depends(get_db)):
    docs = (
        db.query(Document)
        .order_by(Document.created_at.desc())
        .all()
    )

    return [
        {
            "doc_id": d.id,
            "filename": d.filename,
            "created_at": d.created_at.isoformat(),
            "current_version_id": d.current_version_id,
        }
        for d in docs
    ]
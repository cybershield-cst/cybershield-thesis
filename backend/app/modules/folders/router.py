"""Folders for the file-storage view. A NULL parent is the user's root."""
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.modules.auth.tokens import current_user
from app.modules.names import clean_name
from app.storage import delete_cached_copies, delete_objects, ingest_key_for

router = APIRouter()

# Sentinel for "move to root" in PATCH, distinct from "field not sent"
ROOT = "root"


class FolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    parent_id: UUID | None = None

    @field_validator("name")
    @classmethod
    def _name(cls, v: str) -> str:
        return clean_name(v)


class FolderUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    parent_id: UUID | str | None = None  # a folder id, or "root"

    @field_validator("name")
    @classmethod
    def _name(cls, v):
        return v if v is None else clean_name(v)


class FolderOut(BaseModel):
    folder_id: UUID
    name: str
    parent_id: UUID | None
    created_at: datetime


def owned_folder(db: Session, folder_id: UUID | None, user: dict) -> None:
    """404 unless folder_id is None (root) or a folder this user owns."""
    if folder_id is None:
        return
    found = db.execute(
        text("SELECT 1 FROM folders WHERE folder_id = :f AND owner_id = :u"),
        {"f": folder_id, "u": user["user_id"]},
    ).first()
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Folder not found")


def _duplicate() -> HTTPException:
    return HTTPException(status.HTTP_409_CONFLICT, "A folder with that name already exists here")


@router.post("", status_code=status.HTTP_201_CREATED, response_model=FolderOut)
def create_folder(body: FolderCreate, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    owned_folder(db, body.parent_id, user)
    try:
        row = db.execute(
            text(
                "INSERT INTO folders (owner_id, parent_id, name) VALUES (:u, :p, :n) "
                "RETURNING folder_id, name, parent_id, created_at"
            ),
            {"u": user["user_id"], "p": body.parent_id, "n": body.name},
        ).mappings().first()
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _duplicate() from None
    return dict(row)


@router.get("", response_model=list[FolderOut])
def list_folders(parent_id: UUID | None = None, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    owned_folder(db, parent_id, user)
    rows = db.execute(
        text(
            "SELECT folder_id, name, parent_id, created_at FROM folders "
            "WHERE owner_id = :u AND parent_id IS NOT DISTINCT FROM :p ORDER BY lower(name)"
        ),
        {"u": user["user_id"], "p": parent_id},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/all", response_model=list[FolderOut])
def all_folders(user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Every folder, for 'move to' pickers."""
    rows = db.execute(
        text("SELECT folder_id, name, parent_id, created_at FROM folders WHERE owner_id = :u ORDER BY lower(name)"),
        {"u": user["user_id"]},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.get("/{folder_id}/path", response_model=list[FolderOut])
def folder_path(folder_id: UUID, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Breadcrumb trail from the root down to this folder."""
    owned_folder(db, folder_id, user)
    rows = db.execute(
        text(
            "WITH RECURSIVE up AS ("
            "  SELECT folder_id, name, parent_id, created_at, 0 AS depth FROM folders WHERE folder_id = :f "
            "  UNION ALL "
            "  SELECT f.folder_id, f.name, f.parent_id, f.created_at, up.depth + 1 "
            "  FROM folders f JOIN up ON f.folder_id = up.parent_id"
            ") SELECT folder_id, name, parent_id, created_at FROM up ORDER BY depth DESC"
        ),
        {"f": folder_id},
    ).mappings().all()
    return [dict(r) for r in rows]


@router.patch("/{folder_id}", response_model=FolderOut)
def update_folder(folder_id: UUID, body: FolderUpdate, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    owned_folder(db, folder_id, user)
    fields: dict = {}
    if body.name is not None:
        fields["name"] = body.name
    if body.parent_id is not None:
        new_parent = None if body.parent_id == ROOT else UUID(str(body.parent_id))
        owned_folder(db, new_parent, user)
        if new_parent is not None:
            # A folder can't move into itself or anything below it
            in_subtree = db.execute(
                text(
                    "WITH RECURSIVE down AS ("
                    "  SELECT folder_id FROM folders WHERE folder_id = :f "
                    "  UNION ALL SELECT c.folder_id FROM folders c JOIN down ON c.parent_id = down.folder_id"
                    ") SELECT 1 FROM down WHERE folder_id = :p"
                ),
                {"f": folder_id, "p": new_parent},
            ).first()
            if in_subtree:
                raise HTTPException(status.HTTP_409_CONFLICT, "Can't move a folder into itself")
        fields["parent_id"] = new_parent
    if not fields:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Nothing to change")

    sets = ", ".join(f"{k} = :{k}" for k in fields)
    try:
        row = db.execute(
            text(f"UPDATE folders SET {sets} WHERE folder_id = :id RETURNING folder_id, name, parent_id, created_at"),  # nosec B608
            {**fields, "id": folder_id},
        ).mappings().first()
        db.commit()
    except IntegrityError:
        db.rollback()
        raise _duplicate() from None
    return dict(row)


@router.delete("/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_folder(folder_id: UUID, user: dict = Depends(current_user), db: Session = Depends(get_db)):
    """Deletes the folder, its subfolders and every file inside, crypto-shredding each file."""
    owned_folder(db, folder_id, user)
    # Clients' cached copies of these files, removed below like on a single-file delete
    cached = db.execute(
        text(
            "WITH RECURSIVE down AS ("
            "  SELECT folder_id FROM folders WHERE folder_id = :f "
            "  UNION ALL SELECT c.folder_id FROM folders c JOIN down ON c.parent_id = down.folder_id"
            ") SELECT i.share_id, i.package_id FROM share_items i JOIN transfer_packages p "
            "  ON p.package_id = i.package_id WHERE p.folder_id IN (SELECT folder_id FROM down)"
        ),
        {"f": folder_id},
    ).all()
    files = db.execute(
        text(
            "WITH RECURSIVE down AS ("
            "  SELECT folder_id FROM folders WHERE folder_id = :f "
            "  UNION ALL SELECT c.folder_id FROM folders c JOIN down ON c.parent_id = down.folder_id"
            ") DELETE FROM transfer_packages WHERE folder_id IN (SELECT folder_id FROM down) "
            "RETURNING package_id, storage_uuid_path"
        ),
        {"f": folder_id},
    ).all()
    # The files' watermark_log rows are kept as forensic evidence (see transfers.delete_package)
    try:
        db.execute(text("DELETE FROM folders WHERE folder_id = :f"), {"f": folder_id})  # cascades subfolders
    except IntegrityError:
        # A file was uploaded into the tree after the files above were deleted
        # (transfer_packages.folder_id is ON DELETE RESTRICT). Nothing is deleted.
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Files were added while deleting, try again") from None
    db.commit()
    for package_id, vault_key in files:
        delete_objects(ingest_key_for(user["user_id"], package_id), vault_key)
    delete_cached_copies(cached)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

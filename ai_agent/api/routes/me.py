"""
The current user's own settings (PRD 10 "User preferences").

  GET /me/preferences   -> saved preferences (all empty for a new user)
  PUT /me/preferences   -> replace them; colours are normalised with data/taxonomy.py

Stored in users.preferences. The ranking reads these field names, so keep them stable.
"""
from fastapi import APIRouter, Depends
from pymongo.database import Database

from ai_agent.api.common import now
from ai_agent.api.deps import get_current_user_id, get_db
from data.collections import USERS
from data.schemas import Preferences, PreferencesOut

router = APIRouter(prefix="/me", tags=["me"])

@router.get("/preferences", response_model=PreferencesOut)
def get_preferences(user_id: str = Depends(get_current_user_id), db: Database = Depends(get_db)):
    doc = db[USERS].find_one({"_id": user_id}, {"preferences": 1, "preferences_updated_at": 1}) or {}
    return PreferencesOut(**(doc.get("preferences") or {}), updated_at=doc.get("preferences_updated_at"))


@router.put("/preferences", response_model=PreferencesOut)
def put_preferences(body: Preferences, user_id: str = Depends(get_current_user_id),
                    db: Database = Depends(get_db)):
    saved_at = now()
    prefs = body.model_dump()
    # No sign-up flow yet (X-User-Id only): create the user record on first save
    db[USERS].update_one(
        {"_id": user_id},
        {"$set": {"preferences": prefs, "preferences_updated_at": saved_at, "updated_at": saved_at},
         "$setOnInsert": {"name": user_id, "created_at": saved_at}},
        upsert=True,
    )
    return PreferencesOut(**prefs, updated_at=saved_at)

"""Authentication, registration, and profile schemas."""

import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

from lumigrid.models import UserRole


class LoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=1, max_length=255)


class RegisterRequest(BaseModel):
    legal_full_name: str = Field(..., min_length=1, max_length=255)
    email: str = Field(..., min_length=3, max_length=255)
    password: str = Field(..., min_length=4, max_length=255)
    region_id: str = Field(default="SOUTH_WEST_FINLAND", min_length=2, max_length=64)


class UserProfileSchema(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    legal_full_name: str
    email: str
    role: UserRole
    region_id: Optional[str] = None
    admin_level: Optional[int] = None
    version: int
    created_at: Optional[datetime] = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserProfileSchema


class UpdateProfileRequest(BaseModel):
    legal_full_name: Optional[str] = Field(default=None, min_length=1, max_length=255)
    email: Optional[str] = Field(default=None, min_length=3, max_length=255)
    password: Optional[str] = Field(default=None, min_length=4, max_length=255)
    version: int = Field(..., ge=1)


from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import (
    hash_password,
    verify_password,
    create_access_token,
    create_refresh_token,
)

from app.repositories.user_repository import (
    get_user_by_email,
    create_user,
)

from app.repositories.department_repository import (
    get_department_by_id,
)

from app.schemas.auth import (
    SignupRequest,
    LoginRequest,
)


# Department code -> requested role
# Only map roles supported by CampusIQ.
DEPARTMENT_ROLE_MAPPING = {
    "FN": "FINANCE_STAFF",
    "EXAM": "EXAM_STAFF",
    "IT DEPARTMENT": "IT_STAFF",
}


def signup_user(db: Session, data: SignupRequest):
    email = str(data.email).strip().lower()

    # 1. Check whether the email already exists.
    existing_user = get_user_by_email(db, email)

    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Email already registered",
        )

    # 2. Validate the selected department.
    department = get_department_by_id(
        db=db,
        department_id=data.department_id,
    )

    if department is None or not department.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid or inactive department",
        )

    if (department.code or "").strip().upper() == "ADMIN":
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Admin department cannot be selected during registration"
        )

    # 3. Automatically determine requested role.
    department_code = (department.code or "").strip().upper()

    requested_role = DEPARTMENT_ROLE_MAPPING.get(
        department_code,
        "STUDENT",
    )

    # 4. Hash password.
    hashed_password = hash_password(data.password)

    # 5. Create pending user.
    try:
        user = create_user(
            db=db,
            full_name=data.full_name,
            email=email,
            hashed_password=hashed_password,
            department_id=data.department_id,
            requested_role=requested_role,
        )

        return user

    except IntegrityError:
        db.rollback()

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Registration could not be completed",
        )


def login_user(db: Session, data: LoginRequest):
    # 1. Find user by email.
    email = str(data.email).strip().lower()

    user = get_user_by_email(db, email)

    # 2. Validate email and password.
    if (
        not user
        or not user.hashed_password
        or not verify_password(
            data.password,
            user.hashed_password,
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    # 3. Check administrator approval.
    if user.approval_status == "PENDING":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is pending admin approval",
        )

    if user.approval_status == "REJECTED":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your registration was rejected",
        )

    if user.approval_status != "APPROVED":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account has not been approved",
        )

    # 4. Check whether the account is active.
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Your account is inactive",
        )

    # 5. Generate JWT tokens.
    access_token = create_access_token(user.id)
    refresh_token = create_refresh_token(user.id)

    # 6. Return authentication response.
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "user": {
            "id": user.id,
            "full_name": user.full_name,
            "email": user.email,
            "role": user.role,
            "department_id": user.department_id,
            "approval_status": user.approval_status,
        },
    }

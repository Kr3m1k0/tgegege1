from fastapi import FastAPI, HTTPException, Depends, Form, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from sqlmodel import SQLModel, create_engine, Session, select, Field, Relationship
from typing import List, Optional
from datetime import datetime, timedelta
import json
import secrets
from passlib.context import CryptContext
from jose import JWTError, jwt
import redis
from pydantic import BaseModel
import uvicorn
import os

# Конфигурация
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///betting_system.db")
SECRET_KEY = os.getenv("SECRET_KEY", "your-secret-key-change-in-production")
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_MINUTES = int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "30"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "admin-secure-token-change-in-production")
REDIS_URL = os.getenv("REDIS_URL", "redis://redis:6379")

try:
    redis_client = redis.from_url(REDIS_URL)
    redis_client.ping()
    REDIS_AVAILABLE = True
except:
    REDIS_AVAILABLE = False
    print("Redis недоступен. Защита от брутфорса отключена.")

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
security = HTTPBearer()

class BetOption(BaseModel):
    name: str
    coefficient: float

class Bet(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    title: str
    description: Optional[str] = None
    options: str = Field(default="[]")
    is_active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=datetime.now)
    end_time: Optional[datetime] = None
    winning_option: Optional[str] = None
    user_bets: List["UserBet"] = Relationship(back_populates="bet")
    
    def get_options(self) -> List[BetOption]:
        """Преобразует JSON строку в список опций"""
        try:
            options_data = json.loads(self.options)
            return [BetOption(**option) for option in options_data]
        except:
            return []
    
    def set_options(self, options: List[BetOption]):
        """Преобразует список опций в JSON строку"""
        self.options = json.dumps([option.dict() for option in options])

class User(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    username: str = Field(unique=True)
    email: str = Field(unique=True)
    hashed_password: str
    points: float = Field(default=1000.0)  
    is_active: bool = Field(default=True)
    created_at: datetime = Field(default_factory=datetime.now)
    user_bets: List["UserBet"] = Relationship(back_populates="user")

class UserBet(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    user_id: int = Field(foreign_key="user.id")
    bet_id: int = Field(foreign_key="bet.id")
    selected_option: str
    amount: float
    potential_win: float
    is_won: Optional[bool] = None
    created_at: datetime = Field(default_factory=datetime.now)
    user: User = Relationship(back_populates="user_bets")
    bet: Bet = Relationship(back_populates="user_bets")

class UserCreate(BaseModel):
    username: str
    email: str
    password: str

class UserLogin(BaseModel):
    username: str
    password: str

class BetCreate(BaseModel):
    title: str
    description: Optional[str] = None
    options: List[BetOption]
    end_time: Optional[datetime] = None

class BetUpdate(BaseModel):
    title: Optional[str] = None
    description: Optional[str] = None
    options: Optional[List[BetOption]] = None
    is_active: Optional[bool] = None
    end_time: Optional[datetime] = None

class UserBetCreate(BaseModel):
    bet_id: int
    selected_option: str
    amount: float

class BetComplete(BaseModel):
    bet_id: int
    winning_option: str

class UserRating(BaseModel):
    username: str
    points: float
    rank: int

# Создание базы данных
engine = create_engine(DATABASE_URL)

def create_db_and_tables():
    SQLModel.metadata.create_all(engine)

def get_session():
    with Session(engine) as session:
        yield session

# Утилиты для безопасности
def verify_password(plain_password, hashed_password):
    return pwd_context.verify(plain_password, hashed_password)

def get_password_hash(password):
    return pwd_context.hash(password)

def create_access_token(data: dict, expires_delta: Optional[timedelta] = None):
    to_encode = data.copy()
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=15)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt

# Защита от брутфорса
def check_rate_limit(ip: str, max_attempts: int = 5, window: int = 300) -> bool:
    """Проверяет лимит попыток для IP адреса"""
    if not REDIS_AVAILABLE:
        return True
    
    key = f"rate_limit:{ip}"
    current = redis_client.get(key)
    
    if current is None:
        redis_client.setex(key, window, 1)
        return True
    
    if int(current) >= max_attempts:
        return False
    
    redis_client.incr(key)
    return True

def reset_rate_limit(ip: str):
    """Сбрасывает счетчик попыток для IP"""
    if REDIS_AVAILABLE:
        key = f"rate_limit:{ip}"
        redis_client.delete(key)

# Зависимости для аутентификации
async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    session: Session = Depends(get_session)
):
    credentials_exception = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        payload = jwt.decode(credentials.credentials, SECRET_KEY, algorithms=[ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise credentials_exception
    except JWTError:
        raise credentials_exception
    
    user = session.exec(select(User).where(User.username == username)).first()
    if user is None:
        raise credentials_exception
    return user

async def verify_admin_token(credentials: HTTPAuthorizationCredentials = Depends(security)):
    if credentials.credentials != ADMIN_TOKEN:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid admin token"
        )
    return True

# FastAPI приложение
app = FastAPI(title="Betting System API", version="1.0.0")

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # В продакшене указать конкретные домены
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def on_startup():
    create_db_and_tables()

# Health check
@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now()}

# Пользовательские эндпоинты
@app.post("/register", response_model=dict)
async def register_user(
    user_data: UserCreate,
    session: Session = Depends(get_session)
):
    # Проверяем существование пользователя
    existing_user = session.exec(
        select(User).where(
            (User.username == user_data.username) | 
            (User.email == user_data.email)
        )
    ).first()
    
    if existing_user:
        raise HTTPException(
            status_code=400,
            detail="Username or email already registered"
        )
    
    # Создаем нового пользователя
    hashed_password = get_password_hash(user_data.password)
    user = User(
        username=user_data.username,
        email=user_data.email,
        hashed_password=hashed_password
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    
    return {"message": "User registered successfully", "user_id": user.id}

@app.post("/login", response_model=dict)
async def login_user(
    user_data: UserLogin,
    session: Session = Depends(get_session)
):
    # Простая проверка rate limit (в реальном проекте нужен IP пользователя)
    ip = "127.0.0.1"  # В продакшене получаем из request
    if not check_rate_limit(ip):
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Please try again later."
        )
    
    user = session.exec(select(User).where(User.username == user_data.username)).first()
    
    if not user or not verify_password(user_data.password, user.hashed_password):
        raise HTTPException(
            status_code=401,
            detail="Incorrect username or password"
        )
    
    if not user.is_active:
        raise HTTPException(status_code=400, detail="Inactive user")
    
    # Сбрасываем rate limit после успешного входа
    reset_rate_limit(ip)
    
    access_token_expires = timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    access_token = create_access_token(
        data={"sub": user.username}, expires_delta=access_token_expires
    )
    
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user_id": user.id,
        "username": user.username,
        "points": user.points
    }

@app.get("/profile", response_model=dict)
async def get_user_profile(current_user: User = Depends(get_current_user)):
    return {
        "id": current_user.id,
        "username": current_user.username,
        "email": current_user.email,
        "points": current_user.points,
        "created_at": current_user.created_at
    }

@app.get("/bets", response_model=List[dict])
async def get_active_bets(session: Session = Depends(get_session)):
    bets = session.exec(select(Bet).where(Bet.is_active == True)).all()
    result = []
    
    for bet in bets:
        bet_dict = {
            "id": bet.id,
            "title": bet.title,
            "description": bet.description,
            "options": bet.get_options(),
            "created_at": bet.created_at,
            "end_time": bet.end_time,
            "is_active": bet.is_active
        }
        result.append(bet_dict)
    
    return result

@app.post("/place_bet", response_model=dict)
async def place_bet(
    bet_data: UserBetCreate,
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    # Проверяем существование ставки
    bet = session.get(Bet, bet_data.bet_id)
    if not bet or not bet.is_active:
        raise HTTPException(status_code=404, detail="Bet not found or inactive")
    
    # Проверяем время окончания ставки
    if bet.end_time and datetime.now() > bet.end_time:
        raise HTTPException(status_code=400, detail="Betting period has ended")
    
    # Проверяем баланс пользователя
    if current_user.points < bet_data.amount:
        raise HTTPException(status_code=400, detail="Insufficient points")
    
    # Проверяем валидность выбранной опции
    options = bet.get_options()
    selected_option_data = None
    for option in options:
        if option.name == bet_data.selected_option:
            selected_option_data = option
            break
    
    if not selected_option_data:
        raise HTTPException(status_code=400, detail="Invalid bet option")
    
    # Создаем ставку
    potential_win = bet_data.amount * selected_option_data.coefficient
    user_bet = UserBet(
        user_id=current_user.id,
        bet_id=bet_data.bet_id,
        selected_option=bet_data.selected_option,
        amount=bet_data.amount,
        potential_win=potential_win
    )
    
    # Списываем очки с баланса пользователя
    current_user.points -= bet_data.amount
    
    session.add(user_bet)
    session.add(current_user)
    session.commit()
    session.refresh(user_bet)
    
    return {
        "message": "Bet placed successfully",
        "bet_id": user_bet.id,
        "potential_win": potential_win,
        "remaining_points": current_user.points
    }

@app.get("/my_bets", response_model=List[dict])
async def get_user_bets(
    current_user: User = Depends(get_current_user),
    session: Session = Depends(get_session)
):
    user_bets = session.exec(
        select(UserBet).where(UserBet.user_id == current_user.id)
    ).all()
    
    result = []
    for user_bet in user_bets:
        bet_info = session.get(Bet, user_bet.bet_id)
        bet_dict = {
            "id": user_bet.id,
            "bet_title": bet_info.title if bet_info else "Unknown",
            "selected_option": user_bet.selected_option,
            "amount": user_bet.amount,
            "potential_win": user_bet.potential_win,
            "is_won": user_bet.is_won,
            "created_at": user_bet.created_at
        }
        result.append(bet_dict)
    
    return result

@app.get("/leaderboard", response_model=List[UserRating])
async def get_leaderboard(
    limit: int = 10,
    session: Session = Depends(get_session)
):
    users = session.exec(
        select(User).where(User.is_active == True).order_by(User.points.desc()).limit(limit)
    ).all()
    
    leaderboard = []
    for rank, user in enumerate(users, 1):
        leaderboard.append(UserRating(
            username=user.username,
            points=user.points,
            rank=rank
        ))
    
    return leaderboard

# Админские эндпоинты
@app.post("/admin/create_bet", response_model=dict, dependencies=[Depends(verify_admin_token)])
async def create_bet(
    bet_data: BetCreate,
    session: Session = Depends(get_session)
):
    bet = Bet(
        title=bet_data.title,
        description=bet_data.description,
        end_time=bet_data.end_time
    )
    bet.set_options(bet_data.options)
    
    session.add(bet)
    session.commit()
    session.refresh(bet)
    
    return {"message": "Bet created successfully", "bet_id": bet.id}

@app.put("/admin/update_bet/{bet_id}", response_model=dict, dependencies=[Depends(verify_admin_token)])
async def update_bet(
    bet_id: int,
    bet_data: BetUpdate,
    session: Session = Depends(get_session)
):
    bet = session.get(Bet, bet_id)
    if not bet:
        raise HTTPException(status_code=404, detail="Bet not found")
    
    if bet_data.title is not None:
        bet.title = bet_data.title
    if bet_data.description is not None:
        bet.description = bet_data.description
    if bet_data.options is not None:
        bet.set_options(bet_data.options)
    if bet_data.is_active is not None:
        bet.is_active = bet_data.is_active
    if bet_data.end_time is not None:
        bet.end_time = bet_data.end_time
    
    session.add(bet)
    session.commit()
    
    return {"message": "Bet updated successfully"}

@app.post("/admin/complete_bet", response_model=dict, dependencies=[Depends(verify_admin_token)])
async def complete_bet(
    completion_data: BetComplete,
    session: Session = Depends(get_session)
):
    bet = session.get(Bet, completion_data.bet_id)
    if not bet:
        raise HTTPException(status_code=404, detail="Bet not found")
    
    # Устанавливаем победивший вариант
    bet.winning_option = completion_data.winning_option
    bet.is_active = False
    
    # Обновляем все пользовательские ставки
    user_bets = session.exec(select(UserBet).where(UserBet.bet_id == completion_data.bet_id)).all()
    
    winners_count = 0
    total_winnings = 0
    
    for user_bet in user_bets:
        if user_bet.selected_option == completion_data.winning_option:
            user_bet.is_won = True
            user = session.get(User, user_bet.user_id)
            if user:
                user.points += user_bet.potential_win
                session.add(user)
            winners_count += 1
            total_winnings += user_bet.potential_win
        else:
            user_bet.is_won = False
        
        session.add(user_bet)
    
    session.add(bet)
    session.commit()
    
    return {
        "message": "Bet completed successfully",
        "winners_count": winners_count,
        "total_winnings": total_winnings
    }

@app.get("/admin/all_bets", response_model=List[dict], dependencies=[Depends(verify_admin_token)])
async def get_all_bets(session: Session = Depends(get_session)):
    bets = session.exec(select(Bet)).all()
    result = []
    
    for bet in bets:
        bet_dict = {
            "id": bet.id,
            "title": bet.title,
            "description": bet.description,
            "options": bet.get_options(),
            "is_active": bet.is_active,
            "created_at": bet.created_at,
            "end_time": bet.end_time,
            "winning_option": bet.winning_option
        }
        result.append(bet_dict)
    
    return result

@app.get("/admin/users", response_model=List[dict], dependencies=[Depends(verify_admin_token)])
async def get_all_users(session: Session = Depends(get_session)):
    users = session.exec(select(User)).all()
    result = []
    
    for user in users:
        user_dict = {
            "id": user.id,
            "username": user.username,
            "email": user.email,
            "points": user.points,
            "is_active": user.is_active,
            "created_at": user.created_at
        }
        result.append(user_dict)
    
    return result

@app.put("/admin/update_user_points/{user_id}", response_model=dict, dependencies=[Depends(verify_admin_token)])
async def update_user_points(
    user_id: int,
    points: float = Form(...),
    session: Session = Depends(get_session)
):
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    
    user.points = points
    session.add(user)
    session.commit()
    
    return {"message": f"User points updated to {points}"}

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
"""
Pydantic models for LightShowPi Neo API.

These models provide request/response validation and documentation
for all API endpoints.
"""

from pydantic import BaseModel, ConfigDict, Field, field_validator
from typing import Optional, List
from datetime import datetime
from enum import Enum


# Enums for controlled values
class LightshowState(str, Enum):
    """Current state of the lightshow system.

    Shared by the API responses and LightshowManager.
    """
    IDLE = "idle"
    STARTING = "starting"
    PLAYING = "playing"
    STOPPING = "stopping"
    STOPPED = "stopped"
    SCHEDULED = "scheduled"
    PAUSED = "paused"
    TEST_MODE = "test_mode"
    ERROR = "error"


class StopMode(str, Enum):
    """Mode for stopping the lightshow."""
    PAUSE = "pause"  # Pause until next scheduled event
    STOP = "stop"    # Stop completely and disable schedule


class LightshowMode(str, Enum):
    """Lightshow operating modes."""
    PLAYLIST = "playlist"  # Play music with synchronized lights
    AMBIENT = "ambient"    # Lights on steady, no music
    AUDIO_IN = "audio-in"  # Real-time audio input mode
    STREAM_IN = "stream-in"  # Stream input mode


class ClientState(str, Enum):
    """Connection state of a client Pi."""
    ONLINE = "online"
    OFFLINE = "offline"
    ERROR = "error"


class EventType(str, Enum):
    """Types of system events."""
    START = "start"
    STOP = "stop"
    SKIP = "skip"
    REBOOT = "reboot"
    RESTART = "restart"
    ERROR = "error"
    CLIENT_CONNECT = "client_connect"
    CLIENT_DISCONNECT = "client_disconnect"


# User models
class UserCreate(BaseModel):
    """Request model for creating a new user."""
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=8)
    allowed_ips: Optional[List[str]] = None


class UserLogin(BaseModel):
    """Request model for user login."""
    username: str
    password: str
    # Cloudflare Turnstile response; required only for logins via the tunnel
    # when Turnstile is configured
    turnstile_token: Optional[str] = Field(None, max_length=2048)


class AuthConfig(BaseModel):
    """Public login settings for the login page (never includes secrets)."""
    model_config = ConfigDict(extra="forbid")

    turnstile_site_key: Optional[str] = None
    required: bool = False


class PasswordChange(BaseModel):
    """Request model for changing the logged-in user's password."""
    current_password: str
    new_password: str = Field(..., min_length=8, max_length=256)


class UserResponse(BaseModel):
    """Response model for user data."""
    id: int
    username: str
    allowed_ips: Optional[List[str]] = None
    created_at: datetime


class Token(BaseModel):
    """JWT token response."""
    access_token: str
    token_type: str = "bearer"
    role: Optional[str] = None  # admin | operator


class CurrentUser(BaseModel):
    """The logged-in user (GET /api/auth/me)."""
    username: str
    role: str  # admin | operator


# Client models
class ClientCreate(BaseModel):
    """Request model for creating a new client Pi."""
    name: str = Field(..., min_length=1, max_length=100)


class ClientResponse(BaseModel):
    """Response model for client data."""
    id: str
    name: str
    auth_key: str  # Only returned on creation
    ip_address: Optional[str] = None
    last_seen: Optional[datetime] = None
    status: ClientState
    created_at: datetime


class ClientStatus(BaseModel):
    """Status information for a client Pi."""
    id: str
    name: str
    ip_address: Optional[str] = None
    status: ClientState
    last_seen: Optional[datetime] = None


# Schedule models
class ScheduleCreate(BaseModel):
    """Request model for creating a new schedule."""
    start_time: str = Field(..., pattern=r"^([01]\d|2[0-3]):([0-5]\d)$")
    stop_time: str = Field(..., pattern=r"^([01]\d|2[0-3]):([0-5]\d)$")
    mode: LightshowMode = LightshowMode.PLAYLIST
    enabled: bool = True
    days_of_week: List[int] = Field(default=[0, 1, 2, 3, 4, 5, 6])

    @field_validator("days_of_week")
    @classmethod
    def validate_days(cls, v):
        """Validate days of week are 0-6 (0=Sunday, 6=Saturday)."""
        if not all(0 <= day <= 6 for day in v):
            raise ValueError("Days must be 0-6 (0=Sunday, 6=Saturday)")
        return v


class ScheduleUpdate(BaseModel):
    """Request model for updating a schedule (all fields optional)."""
    start_time: Optional[str] = Field(None, pattern=r"^([01]\d|2[0-3]):([0-5]\d)$")
    stop_time: Optional[str] = Field(None, pattern=r"^([01]\d|2[0-3]):([0-5]\d)$")
    mode: Optional[LightshowMode] = None
    enabled: Optional[bool] = None
    days_of_week: Optional[List[int]] = None

    @field_validator("days_of_week")
    @classmethod
    def validate_days(cls, v):
        """Validate days of week are 0-6 (0=Sunday, 6=Saturday)."""
        if v is not None and not all(0 <= day <= 6 for day in v):
            raise ValueError("Days must be 0-6 (0=Sunday, 6=Saturday)")
        return v


class ScheduleResponse(BaseModel):
    """Response model for schedule data."""
    id: int
    start_time: str
    stop_time: str
    mode: str
    enabled: bool
    days_of_week: List[int]
    updated_by: Optional[str] = None
    updated_at: datetime


class ScheduledEventResponse(BaseModel):
    """Response model for upcoming scheduled events."""
    schedule_id: int
    action: str  # "start" or "stop"
    time: str  # ISO 8601 datetime
    job_id: str


# Playlist models
class PlaylistCreate(BaseModel):
    """Request model for creating a new playlist."""
    name: str = Field(..., min_length=1, max_length=100)


class PlaylistResponse(BaseModel):
    """Response model for playlist data."""
    id: int
    name: str
    file_path: str
    is_active: bool
    song_count: int = 0
    created_at: datetime


# Song models
class SongResponse(BaseModel):
    """Response model for song data."""
    id: int
    playlist_id: Optional[int] = None
    file_path: str
    title: Optional[str] = None
    artist: Optional[str] = None
    duration: Optional[float] = None
    file_size: Optional[int] = None
    uploaded_at: datetime


class SongUpload(BaseModel):
    """Metadata for song upload."""
    title: Optional[str] = None
    artist: Optional[str] = None
    playlist_id: Optional[int] = None


# Lightshow control models
class LightshowStart(BaseModel):
    """Request model for starting the lightshow."""
    mode: Optional[LightshowMode] = None
    playlist: Optional[str] = None
    resume_schedule: bool = True


class LightshowStop(BaseModel):
    """Request model for stopping the lightshow."""
    mode: StopMode = StopMode.PAUSE


class LightshowStatus(BaseModel):
    """Response model for lightshow status."""
    state: LightshowState
    mode: Optional[str] = None
    current_song: Optional[str] = None
    current_song_id: Optional[int] = None
    playlist: Optional[str] = None
    elapsed_time: Optional[float] = None
    total_time: Optional[float] = None
    # True for a show this API didn't start (cron, by hand): adopted, not owned
    started_outside_api: bool = False
    schedule_enabled: bool
    next_scheduled_event: Optional[str] = None  # ISO 8601 datetime
    next_scheduled_action: Optional[str] = None  # "start" or "stop"
    clients: List[ClientStatus] = []


# Test mode models
class ChannelControl(BaseModel):
    """Request model for controlling a specific channel.

    `channel` is a 0-based index; the upper bound is the configured channel
    count and is checked at runtime.
    """
    channel: int = Field(..., ge=0)
    state: bool  # True = on, False = off
    brightness: Optional[float] = Field(None, ge=0.0, le=1.0)  # PWM channels only
    client_id: Optional[str] = None  # If None, applies to server (clients not supported yet)


class TestPattern(str, Enum):
    """Test patterns available in test mode."""
    FLASH = "flash"
    FADE = "fade"
    CYLON = "cylon"
    STEP = "step"
    DANCE = "dance"
    RANDOM_PATTERN = "random_pattern"


class TestModeAll(BaseModel):
    """Request model for switching all channels."""
    on: bool


class TestModePatternRequest(BaseModel):
    """Request model for running a test pattern."""
    name: TestPattern


class TestModeStatus(BaseModel):
    """Response model for test mode status."""
    active: bool
    channel_count: Optional[int] = None
    channels: List[float] = []
    timeout_seconds: float
    seconds_remaining: Optional[float] = None
    entered_by: Optional[str] = None
    exit_reason: Optional[str] = None
    pid: Optional[int] = None


# Analytics models
class SongPlayStats(BaseModel):
    """Statistics for a song."""
    song_id: int
    title: Optional[str] = None
    play_count: int
    skip_count: int
    completion_rate: float  # 0.0 - 1.0


class PopularSongsResponse(BaseModel):
    """Response model for popular songs."""
    most_played: List[SongPlayStats]
    most_skipped: List[SongPlayStats]
    highest_completion: List[SongPlayStats]


# System models
class SystemHealth(BaseModel):
    """System health status."""
    api_version: str
    uptime: float  # seconds
    cpu_usage: Optional[float] = None
    memory_usage: Optional[float] = None
    disk_usage: Optional[float] = None
    lightshow_state: LightshowState
    database_ok: bool
    clients_online: int
    # This Pi's role: "client" | "server" | "standalone" (networking off)
    role: str = "standalone"
    # [network] networking mode (off, server, client, sacn_server, sacn_client, ...)
    networking: str = "off"


class SystemEvent(BaseModel):
    """System event record."""
    id: int
    event_type: EventType
    client_id: Optional[str] = None
    details: Optional[str] = None
    timestamp: datetime


# WebSocket models
class WSMessage(BaseModel):
    """WebSocket message format."""
    type: str
    data: dict


class WSStatusUpdate(BaseModel):
    """WebSocket status update message."""
    type: str = "status_update"
    state: LightshowState
    current_song: Optional[str] = None
    elapsed_time: Optional[float] = None

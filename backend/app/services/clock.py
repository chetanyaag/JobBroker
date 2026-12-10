from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models import AppSetting


class SimulatedClock:
    SETTING_KEY = "simulated_time"

    def __init__(self, initial_time: datetime) -> None:
        self.initial_time = initial_time

    def now(self, session: Session) -> datetime:
        setting = session.get(AppSetting, self.SETTING_KEY)
        if setting is None:
            setting = AppSetting(key=self.SETTING_KEY, value=self.initial_time.isoformat())
            session.add(setting)
            session.flush()
        return datetime.fromisoformat(setting.value)

    def set(self, session: Session, value: datetime) -> datetime:
        setting = session.get(AppSetting, self.SETTING_KEY)
        if setting is None:
            setting = AppSetting(key=self.SETTING_KEY, value=value.isoformat())
            session.add(setting)
        else:
            setting.value = value.isoformat()
        session.flush()
        return value

    def advance(self, session: Session, minutes: float) -> datetime:
        return self.set(session, self.now(session) + timedelta(minutes=minutes))

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Bills Tracker"
    mongo_uri: str = "mongodb://localhost:27017"
    mongo_db: str = "bills_tracker"
    debug: bool = False

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


settings = Settings()
